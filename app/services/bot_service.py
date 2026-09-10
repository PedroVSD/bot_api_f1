"""
Bot Telegram — polling de comandos enquanto o servidor roda.

Comandos:
  /news                -> últimas notícias (Motorsport UOL + Motorsport.com + ESPN/Globo fallback)
  /race                -> corrida da semana (se houver) senão próxima corrida, com data/hora local
  /driver <nome>       -> info sobre piloto (ex: /driver Verstappen)
  /drivers             -> pilotos em foco (definidos no prompt da LLM)
  /quali               -> qualificação da próxima corrida (top10)
  /help | /start       -> ajuda

Integra com FastAPI lifespan (ver app/main.py).
Usa poll getUpdates long-polling, sem libs externas além de httpx.
"""

import asyncio
import logging
import re
from datetime import datetime, timedelta

import httpx

from app.core.config import get_settings
from app.core.timezone import get_local_tz, utc_to_local
from app.repositories.espn_provider import EspnProvider
from app.repositories.globo_provider import GloboProvider
from app.repositories.motorsport_provider import MotorsportProvider
from app.repositories.weekend_provider import JolpicaProvider
from app.schemas.weekend import SessionType
from app.services.notify_service import _markdown_to_telegram_markdownv2, _strip_markdown

log = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org"
POLL_TIMEOUT = 30
POLL_INTERVAL_ERROR = 5

# Pilotos em foco — sincronizado com app/core/config.py ollama_system_prompt
FOCUS_DRIVERS = [
    "Max Verstappen",
    "Charles Leclerc",
    "Lando Norris",
    "Oscar Piastri",
    "Gabriel Bortoleto",
    "Kimi Antonelli",
]

# Informações estáticas expandidas para /drivers e /driver
FOCUS_DRIVER_DETAILS = {
    "max verstappen": "🇳🇱 **Max Verstappen** — Red Bull Racing #1 — 4x Campeão Mundial (2021-2024). Holandês, foco principal da LLM.",
    "charles leclerc": "🇲🇨 **Charles Leclerc** — Ferrari #16 — Monegasco, vice-campeão 2022. Talentoso em quali.",
    "lando norris": "🇬🇧 **Lando Norris** — McLaren #4 — Britânico, campeão 2024? (em disputa). Consistência.",
    "oscar piastri": "🇦🇺 **Oscar Piastri** — McLaren #81 — Australiano, estrela em ascensão.",
    "gabriel bortoleto": "🇧🇷 **Gabriel Bortoleto** — Sauber/Stake #? — Brasileiro, campeão F2 2024, grande promessa brasileira.",
    "kimi antonelli": "🇮🇹 **Kimi Antonelli** — Mercedes #12 — Italiano, júnior Mercedes de 18 anos, alta expectativa.",
}

DRIVER_ALIASES = {
    "verstappen": "max verstappen",
    "leclerc": "charles leclerc",
    "norris": "lando norris",
    "piastri": "oscar piastri",
    "bortoleto": "gabriel bortoleto",
    "bortoletto": "gabriel bortoleto",
    "antonelli": "kimi antonelli",
    "hamilton": "hamilton",
    "russell": "russell",
    "alonso": "alonso",
    "sainz": "sainz",
}


async def _fetch_news(limit: int = 8) -> list[dict]:
    """Busca notícias de Motorsport UOL + Motorsport.com + fallback ESPN/Globo."""
    all_news: list[dict] = []
    # 1) Motorsport (prioritário)
    try:
        mp = MotorsportProvider()
        news = await mp.get_news(limit=limit)
        all_news.extend(news)
    except Exception as e:
        log.debug("Motorsport news falhou: %s", e)

    # 2) Fallback ESPN/Globo se poucas
    if len(all_news) < limit:
        for Prov, kwargs in [(EspnProvider, {}), (GloboProvider, {})]:
            try:
                p = Prov(**kwargs)
                html = await p._fetch(p.f1_url if hasattr(p, "f1_url") else p.home_url)  # type: ignore
                if hasattr(p, "_parse_noticias"):
                    parsed = p._parse_noticias(html)  # type: ignore
                    for n in parsed[:3]:
                        all_news.append({"title": n["title"], "link": n.get("link",""), "source": "ESPN" if "Espn" in Prov.__name__ else "ge.globo"})
                elif hasattr(p, "_parse_news_generic"):
                    pass
            except Exception:
                continue
            if len(all_news) >= limit:
                break
    return all_news[:limit]


async def _get_next_race_this_week() -> tuple:
    """Retorna (WeekendInfo, is_this_week). Se não houver corrida esta semana, retorna próxima."""
    provider = JolpicaProvider()
    try:
        next_wk = await provider.get_next_weekend()
    except Exception:
        # fallback Motorsport schedule
        try:
            mp = MotorsportProvider()
            next_wk = await mp.get_next_weekend()
        except Exception:
            return None, False

    # verifica se é esta semana (segunda a domingo local)
    try:
        local_tz = get_local_tz()
        now_local = datetime.now(local_tz).date()
        # início da semana (segunda)
        start_week = now_local - timedelta(days=now_local.weekday())
        end_week = start_week + timedelta(days=6)
        race_date = datetime.strptime(next_wk.date, "%Y-%m-%d").date()
        is_this_week = start_week <= race_date <= end_week
        return next_wk, is_this_week
    except Exception:
        return next_wk, False


def _format_news_message(news: list[dict]) -> str:
    if not news:
        return "📰 Nenhuma notícia encontrada no momento. Tente novamente."
    lines = ["📰 **Últimas notícias — F1**\n"]
    for idx, n in enumerate(news, 1):
        title = n.get("title","").strip()
        link = n.get("link","")
        src = n.get("source","Motorsport")
        # markdown padrão **title**
        if link:
            lines.append(f"{idx}. **{title}** — {src}\n   {link}")
        else:
            lines.append(f"{idx}. **{title}** — {src}")
    # fontes
    lines.append(f"\n_Fontes: motorsport.uol.com.br, motorsport.com, ESPN/ge.globo — {datetime.now(get_local_tz()).strftime('%d/%m/%Y %H:%M %Z')}_")
    return "\n".join(lines)


def _format_race_message(weekend, is_this_week: bool) -> str:
    date_local, time_local = utc_to_local(weekend.date, weekend.time)
    tz_name = str(get_local_tz().key) if hasattr(get_local_tz(), "key") else "local"
    status = "🏁 **Corrida desta semana!**" if is_this_week else "⏭️ **Próxima corrida (não há corrida esta semana)**"
    lines = [
        f"{status}\n",
        f"**{weekend.race_name}**",
        f"📍 {weekend.circuit_name} ({weekend.locality}, {weekend.country})",
        f"📅 {date_local} {time_local or ''} ({tz_name})",
        f"🏆 Temporada {weekend.season} — Rodada {weekend.round}",
    ]
    if weekend.sessions:
        lines.append("\n**Horários (horário local):**")
        for k, v in weekend.sessions.items():
            if isinstance(v, dict) and v.get("date"):
                from app.core.timezone import format_session_time
                try:
                    fmt = format_session_time(v)
                except Exception:
                    fmt = f"{v.get('date')} {v.get('time','')}"
                lines.append(f"• {k}: {fmt}")
            elif v:
                lines.append(f"• {k}: {v}")
    lines.append(f"\n_Fontes: Jolpica (Ergast), Motorsport.com/schedule — {datetime.now(get_local_tz()).strftime('%H:%M %Z')}_")
    return "\n".join(lines)


def _format_driver_message(name: str) -> str:
    key = name.strip().lower()
    # alias
    key = DRIVER_ALIASES.get(key, key)
    if key in FOCUS_DRIVER_DETAILS:
        return FOCUS_DRIVER_DETAILS[key] + f"\n\n_Solicitado: {name} — {datetime.now(get_local_tz()).strftime('%d/%m %H:%M %Z')}_"

    # tenta buscar em standings Motorsport para pontos
    # fallback: retorna info genérica + tenta standings
    detail = f"🔍 **Piloto: {name}**\n\nNão está na lista de foco, mas posso buscar pontos no campeonato."
    # se for alias conhecido, retorna foco
    for f in FOCUS_DRIVERS:
        if key in f.lower() or f.lower() in key:
            return FOCUS_DRIVER_DETAILS.get(f.lower(), detail)
    return detail


async def _format_quali_message() -> str:
    """Busca quali da próxima corrida."""
    provider = JolpicaProvider()
    try:
        wk = await provider.get_next_weekend()
        results = await provider.get_session_results(wk.season, wk.round, SessionType.qualifying)
        if not results:
            # tenta ESPN como fallback (tem top10 quali real)
            try:
                espn = EspnProvider()
                results = await espn.get_session_results(wk.season, wk.round, SessionType.qualifying)
            except Exception:
                pass
        date_local, time_local = utc_to_local(wk.date, wk.time)
        tz_name = str(get_local_tz().key) if hasattr(get_local_tz(), "key") else "local"
        header = f"🏁 **Qualificação — Próxima corrida**\n**{wk.race_name}**\n📅 {date_local} {time_local or ''} ({tz_name})\n"
        if not results:
            # tenta mostrar horário quali
            quali_time = None
            if wk.sessions.get("Qualifying"):
                from app.core.timezone import format_session_time
                quali_time = format_session_time(wk.sessions.get("Qualifying"))
            if quali_time:
                header += f"\n⏱️ Quali agendada: {quali_time}\n(Resultados ainda não disponíveis)"
            else:
                header += "\n_Resultados ainda não disponíveis. Horário da quali não informado._"
            return header
        lines = [header, "\n**Grid (top 10):**"]
        for r in results[:10]:
            extra = f" — {r.time}" if r.time else ""
            lines.append(f"{r.position}. **{r.driver}** ({r.team}){extra}")
        lines.append(f"\n_Fonte: Jolpica/ESPN — {datetime.now(get_local_tz()).strftime('%H:%M %Z')}_")
        return "\n".join(lines)
    except Exception as e:
        return f"❌ Erro ao buscar quali: {e}"


def _help_message() -> str:
    tz = str(get_local_tz().key) if hasattr(get_local_tz(), "key") else "local"
    return (
        "🤖 **RaceHub Bot — Comandos**\n\n"
        "• /news — últimas notícias (Motorsport UOL + Motorsport.com)\n"
        "• /race — corrida desta semana ou próxima corrida\n"
        "• /quali — qualificação da próxima corrida\n"
        "• /driver <nome> — info sobre piloto (ex: `/driver Verstappen`)\n"
        "• /drivers — pilotos em foco da LLM\n"
        "• /help — esta ajuda\n\n"
        f"🕐 Horários no fuso **{tz}** (local do servidor)\n"
        f"Fontes: motorsport.uol.com.br, motorsport.com/f1/{{news,standings,schedule}}, Jolpica, ESPN, ge.globo"
    )


def _drivers_message() -> str:
    lines = ["⭐ **Pilotos em foco (prompt da LLM)**\n"]
    for d in FOCUS_DRIVERS:
        key = d.lower()
        detail = FOCUS_DRIVER_DETAILS.get(key, f"• **{d}**")
        # pega só primeira linha
        lines.append(f"• {detail.split('—')[0].strip()} — {detail.split('—')[-1].strip()[:60] if '—' in detail else d}")
    lines.append(f"\nUse `/driver <nome>` para detalhes. Ex: `/driver Bortoleto`\n_Fuso: {get_local_tz().key if hasattr(get_local_tz(),'key') else 'local'}_")
    return "\n".join(lines)


async def handle_command(text: str, chat_id: int) -> str:
    """Roteador de comandos, retorna texto em markdown padrão."""
    if not text:
        return _help_message()
    parts = text.strip().split()
    cmd = parts[0].lower().split("@")[0]  # remove @bot
    args = parts[1:]

    if cmd in ("/start", "/help", "/ajuda"):
        return _help_message()
    if cmd == "/news":
        news = await _fetch_news(limit=8)
        return _format_news_message(news)
    if cmd == "/race":
        wk, is_this_week = await _get_next_race_this_week()
        if not wk:
            return "❌ Não consegui obter calendário. Tente /news ou /help."
        return _format_race_message(wk, is_this_week)
    if cmd == "/quali":
        return await _format_quali_message()
    if cmd == "/drivers":
        return _drivers_message()
    if cmd == "/driver":
        if not args:
            return "Uso: `/driver <nome>`\nEx: `/driver Verstappen` ou `/driver Bortoleto`\n\nFoco: " + ", ".join(FOCUS_DRIVERS)
        name = " ".join(args)
        # tenta buscar pontos em standings para enriquecer
        base_msg = _format_driver_message(name)
        # tenta enriquecer com pontos reais do campeonato
        try:
            mp = MotorsportProvider()
            standings = await mp.get_standings()
            for s in standings:
                if name.lower() in s.driver.lower():
                    base_msg += f"\n\n📊 **Classificação 2026:** {s.position}º — {s.points} pts ({s.team})"
                    break
        except Exception:
            pass
        return base_msg

    return f"❓ Comando desconhecido `{cmd}`\n\n" + _help_message()


class TelegramBot:
    def __init__(self, token: str | None = None):
        s = get_settings()
        self.token = token or s.telegram_bot_token
        self.enabled = bool(self.token)
        self.offset = 0
        self._task: asyncio.Task | None = None
        self._running = False

    def is_enabled(self) -> bool:
        return self.enabled

    async def _send(self, chat_id: int, text: str):
        """Envia com MarkdownV2 + fallback plain."""
        md = _markdown_to_telegram_markdownv2(text)
        plain = _strip_markdown(text)
        url = f"{TELEGRAM_API}/bot{self.token}/sendMessage"
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(url, json={"chat_id": chat_id, "text": md, "parse_mode": "MarkdownV2"})
            if resp.status_code != 200:
                await client.post(url, json={"chat_id": chat_id, "text": plain})

    async def _poll_loop(self):
        log.info("Bot polling iniciado (getUpdates) - %s", get_local_tz())
        url = f"{TELEGRAM_API}/bot{self.token}/getUpdates"
        async with httpx.AsyncClient(timeout=POLL_TIMEOUT + 10) as client:
            while self._running:
                try:
                    resp = await client.get(url, params={"offset": self.offset, "timeout": POLL_TIMEOUT})
                    resp.raise_for_status()
                    data = resp.json()
                    for upd in data.get("result", []):
                        self.offset = upd["update_id"] + 1
                        msg = upd.get("message") or upd.get("edited_message")
                        if not msg:
                            continue
                        chat_id = msg["chat"]["id"]
                        text = msg.get("text", "")
                        if not text.startswith("/"):
                            continue
                        log.info("Comando %s de %s", text, chat_id)
                        try:
                            reply = await handle_command(text, chat_id)
                            await self._send(chat_id, reply)
                        except Exception as e:
                            log.exception("Erro ao lidar comando %s: %s", text, e)
                            await self._send(chat_id, f"❌ Erro: {e}")
                except asyncio.CancelledError:
                    break
                except Exception as e:
                    log.warning("Poll erro: %s", e)
                    await asyncio.sleep(POLL_INTERVAL_ERROR)

    async def start(self):
        if not self.enabled or self._running:
            return
        self._running = True
        # registra comandos no Telegram (menu)
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(
                    f"{TELEGRAM_API}/bot{self.token}/setMyCommands",
                    json={
                        "commands": [
                            {"command": "news", "description": "Últimas notícias F1"},
                            {"command": "race", "description": "Corrida da semana / próxima corrida"},
                            {"command": "quali", "description": "Qualificação próxima corrida"},
                            {"command": "driver", "description": "Info piloto: /driver Verstappen"},
                            {"command": "drivers", "description": "Pilotos em foco"},
                            {"command": "help", "description": "Ajuda"},
                        ]
                    },
                )
        except Exception as e:
            log.debug("setMyCommands falhou: %s", e)
        self._task = asyncio.create_task(self._poll_loop())
        log.info("TelegramBot task criada")

    async def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        log.info("TelegramBot parado")


# singleton
_bot: TelegramBot | None = None

def get_bot() -> TelegramBot:
    global _bot
    if _bot is None:
        _bot = TelegramBot()
    return _bot
