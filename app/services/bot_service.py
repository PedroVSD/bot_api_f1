"""
Bot Telegram — responde comandos por polling enquanto o servidor roda.

Sobe e desce junto com a API (ver lifespan em app/main.py).
"""

import asyncio
import logging
from datetime import datetime, timedelta

import httpx

from app.core.config import get_settings
from app.core.text import normalize
from app.core.timezone import get_local_tz, utc_to_local
from app.repositories.weekend_provider import WeekendNotFound, format_sessions
from app.schemas.weekend import NewsItem, SessionResultItem, SessionType, StandingItem, WeekendInfo
from app.services.live_service import LiveTracker, format_live, get_live
from app.services.news_service import get_news
from app.services.notify_service import send_telegram
from app.services.standings_service import find_driver, get_standings
from app.services.weekend_service import get_current_weekend_info, get_next_weekend_info, get_results

log = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org"
POLL_TIMEOUT = 30
POLL_INTERVAL_ERROR = 5
LIVE_INTERVAL = 30  # segundos entre leituras com sessão em andamento
IDLE_INTERVAL = 60  # e sem sessão

# Pilotos em foco — os mesmos citados em config.py (llm_system_prompt)
FOCUS_DRIVERS = [
    "Max Verstappen",
    "Charles Leclerc",
    "Lando Norris",
    "Oscar Piastri",
    "Gabriel Bortoleto",
    "Kimi Antonelli",
]

COMMANDS = [
    ("news", "Últimas notícias da F1"),
    ("live", "Sessão ao vivo (/live on avisa as mudanças)"),
    ("race", "Corrida da semana ou próxima corrida"),
    ("quali", "Resultado da qualificação"),
    ("standings", "Classificação do campeonato"),
    ("driver", "Info de um piloto: /driver Bortoleto"),
    ("drivers", "Pilotos em foco"),
    ("help", "Ajuda"),
]


def _format_news(news: list[NewsItem]) -> str:
    if not news:
        return "📰 Nenhuma notícia encontrada no momento. Tente novamente."
    lines = ["📰 **Últimas notícias — F1**"]
    for idx, n in enumerate(news, 1):
        when = f", {n.published.astimezone(get_local_tz()).strftime('%d/%m')}" if n.published else ""
        title = n.title.replace("[", "(").replace("]", ")").replace("*", "")
        lines.append(f"\n{idx}. [{title}]({n.link}) — {n.source}{when}")
    return "\n".join(lines)


def _format_race(weekend: WeekendInfo) -> str:
    date_local, time_local = utc_to_local(weekend.date, weekend.time)
    today = datetime.now(get_local_tz()).date()
    week_start = today - timedelta(days=today.weekday())
    this_week = week_start <= datetime.strptime(date_local, "%Y-%m-%d").date() <= week_start + timedelta(days=6)
    lines = [
        "🏁 **Corrida desta semana!**" if this_week else "⏭️ **Próxima corrida (não há corrida esta semana)**",
        "",
        f"**{weekend.race_name}**",
        f"📍 {weekend.circuit_name} ({weekend.locality}, {weekend.country})",
        f"📅 {date_local} {time_local or ''}",
        f"🏆 Temporada {weekend.season} — Rodada {weekend.round}",
    ]
    sessions = format_sessions(weekend)
    if sessions:
        lines += ["", "**Horários (horário local):**", *[f"• {s}" for s in sessions]]
    return "\n".join(lines)


def _format_quali(weekend: WeekendInfo, results: list[SessionResultItem], source: str | None) -> str:
    lines = [f"⏱️ **Qualificação — {weekend.race_name}** ({weekend.season})", ""]
    if not results:
        lines.append("Resultado ainda não disponível.")
        lines += [f"• {s}" for s in format_sessions(weekend) if s.startswith("Qualificação:")]
        return "\n".join(lines)
    for r in results[:10]:
        team = f" ({r.team})" if r.team else ""
        lines.append(f"{r.position}. **{r.driver}**{team}{f' — {r.time}' if r.time else ''}")
    return "\n".join([*lines, "", f"_Fonte: {source}. Punições no grid não estão incluídas._"])


def _format_standings(standings: list[StandingItem], top: int = 20) -> str:
    if not standings:
        return "❌ Não consegui obter a classificação agora."
    lines = [f"🏆 **Campeonato {standings[0].season}**", ""]
    lines += [
        f"{s.position}. **{s.driver}**{f' ({s.team})' if s.team else ''} — {s.points} pts" for s in standings[:top]
    ]
    return "\n".join(lines)


def _format_driver(s: StandingItem) -> str:
    lines = [f"🏎️ **{s.driver}**{f' #{s.number}' if s.number else ''}"]
    if s.team:
        lines.append(f"Equipe: {s.team}")
    if s.nationality:
        lines.append(f"Nacionalidade: {s.nationality}")
    lines.append(f"📊 Campeonato {s.season}: {s.position}º — {s.points} pts")
    if s.wins is not None:
        lines.append(f"Vitórias no ano: {s.wins}")
    return "\n".join(lines)


async def _driver_message(name: str) -> str:
    if not name:
        return "Uso: `/driver <nome>`\nEx: `/driver Bortoleto`"
    standings = await get_standings()
    driver = find_driver(standings, name)
    if driver:
        return _format_driver(driver)
    if not standings:
        return "❌ Não consegui obter os dados do campeonato agora."
    return f"Não encontrei **{name}** no campeonato {standings[0].season}. Veja a lista em /standings."


async def _drivers_message() -> str:
    standings = {normalize(s.driver): s for s in await get_standings()}
    lines = ["⭐ **Pilotos em foco**", ""]
    for name in FOCUS_DRIVERS:
        s = standings.get(normalize(name))
        lines.append(f"• **{name}**" + (f" — {s.team or '?'}, {s.position}º com {s.points} pts" if s else ""))
    return "\n".join([*lines, "", "Detalhes: `/driver <nome>`"])


def _help_message() -> str:
    return "\n".join(
        [
            "🤖 **RaceHub Bot — Comandos**",
            "",
            *[f"• /{name} — {description}" for name, description in COMMANDS],
            "",
            f"🕐 Horários no fuso **{get_local_tz()}**",
        ]
    )


class TelegramBot:
    def __init__(self, token: str | None = None):
        self.token = token or get_settings().telegram_bot_token
        self.offset = 0
        self._running = False
        self._tasks: list[asyncio.Task] = []
        self.live_chats: set[int] = set()  # em memória: reiniciar o servidor zera as inscrições
        self.tracker = LiveTracker()

    def is_enabled(self) -> bool:
        return bool(self.token)

    def is_running(self) -> bool:
        return self._running

    async def _send(self, chat_id: int, text: str) -> None:
        async with httpx.AsyncClient(timeout=15) as client:
            error = await send_telegram(client, self.token or "", chat_id, text)
        if error:
            log.warning("Telegram recusou mensagem para %s: %s", chat_id, error)

    # ---------- comandos ----------

    async def handle_command(self, text: str, chat_id: int) -> str:
        """Devolve a resposta em markdown padrão."""
        parts = text.split()
        cmd = parts[0].lower().split("@")[0]  # em grupos vem como /news@bot
        args = parts[1:]

        if cmd in ("/start", "/help", "/ajuda"):
            return _help_message()
        if cmd == "/news":
            return _format_news(await get_news(limit=8))
        if cmd in ("/live", "/aovivo"):
            return await self._live_command(args, chat_id)
        if cmd == "/race":
            return _format_race(await get_next_weekend_info("all"))
        if cmd == "/quali":
            weekend = await get_current_weekend_info("all")
            return _format_quali(weekend, *await get_results(weekend, SessionType.qualifying))
        if cmd in ("/standings", "/campeonato"):
            return _format_standings(await get_standings())
        if cmd == "/drivers":
            return await _drivers_message()
        if cmd == "/driver":
            return await _driver_message(" ".join(args))
        return f"❓ Comando desconhecido `{cmd}`\n\n" + _help_message()

    async def _live_command(self, args: list[str], chat_id: int) -> str:
        option = args[0].lower() if args else ""
        if option == "off":
            self.live_chats.discard(chat_id)
            return "🔕 Avisos ao vivo desativados."
        session = await get_live()
        if option == "on":
            if not self.live_chats:
                self.tracker.prime(session)
            self.live_chats.add(chat_id)
            return "🔔 **Avisos ao vivo ativados.** Use `/live off` para parar.\n\n" + format_live(session)
        return format_live(session)

    # ---------- laços ----------

    async def _live_loop(self) -> None:
        while self._running:
            interval = IDLE_INTERVAL
            if self.live_chats:
                try:
                    session = await get_live(with_events=False)
                    if session and session.status == "live":
                        interval = LIVE_INTERVAL
                    update = self.tracker.update(session)
                    if update:
                        await asyncio.gather(
                            *[self._send(c, update) for c in list(self.live_chats)], return_exceptions=True
                        )
                except Exception as e:
                    log.warning("Acompanhamento ao vivo falhou: %r", e)
            await asyncio.sleep(interval)

    async def _reply(self, text: str, chat_id: int) -> None:
        log.info("Comando %s de %s", text, chat_id)
        try:
            reply = await self.handle_command(text, chat_id)
        except WeekendNotFound as e:
            reply = f"❌ {e}"
        except Exception:
            log.exception("Erro no comando %s", text)
            reply = "❌ Não consegui buscar os dados agora. Tente de novo em instantes."
        await self._send(chat_id, reply)

    async def _poll_loop(self) -> None:
        url = f"{TELEGRAM_API}/bot{self.token}/getUpdates"
        async with httpx.AsyncClient(timeout=POLL_TIMEOUT + 10) as client:
            while self._running:
                try:
                    resp = await client.get(url, params={"offset": self.offset, "timeout": POLL_TIMEOUT})
                    if resp.status_code != 200:
                        # sem raise_for_status: a mensagem dele inclui a URL com o token
                        log.warning("getUpdates respondeu %s", resp.status_code)
                        await asyncio.sleep(POLL_INTERVAL_ERROR)
                        continue
                    for update in resp.json().get("result", []):
                        self.offset = update["update_id"] + 1
                        msg = update.get("message") or update.get("edited_message") or {}
                        if msg.get("text", "").startswith("/"):
                            await self._reply(msg["text"], msg["chat"]["id"])
                except Exception as e:
                    log.warning("Polling falhou: %s", type(e).__name__)
                    await asyncio.sleep(POLL_INTERVAL_ERROR)

    # ---------- ciclo de vida ----------

    async def start(self) -> None:
        if not self.is_enabled() or self._running:
            return
        self._running = True
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(
                    f"{TELEGRAM_API}/bot{self.token}/setMyCommands",
                    json={"commands": [{"command": c, "description": d} for c, d in COMMANDS]},
                )
        except httpx.HTTPError as e:
            log.warning("setMyCommands falhou: %s", type(e).__name__)
        self._tasks = [asyncio.create_task(self._poll_loop()), asyncio.create_task(self._live_loop())]

    async def stop(self) -> None:
        self._running = False
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []


_bot: TelegramBot | None = None


def get_bot() -> TelegramBot:
    global _bot
    if _bot is None:
        _bot = TelegramBot()
    return _bot
