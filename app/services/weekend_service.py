"""
Orquestrador: fontes -> LLM -> notificação.

Fontes de DADOS dizem o que aconteceu na pista; fontes de NOTÍCIAS dão contexto.
A ESPN é as duas coisas.
"""

import asyncio
import logging
from datetime import datetime, timezone

from app.core.config import get_settings
from app.repositories.espn_provider import EspnProvider
from app.repositories.openf1_provider import OpenF1Provider
from app.repositories.weekend_provider import (
    CalendarProvider,
    JolpicaProvider,
    WeekendNotFound,
    build_raw_message,
    race_start,
)
from app.schemas.weekend import (
    NotifyRequest,
    NotifyResponse,
    SessionResultItem,
    SessionType,
    StandingItem,
    WeekendInfo,
)
from app.services.llm_service import enhance
from app.services.news_service import NEWS_SOURCES, get_news
from app.services.notify_service import EmailNotifier, TelegramNotifier
from app.services.standings_service import get_standings

log = logging.getLogger(__name__)

# Ordem de preferência para resultados: da mais completa (tempos, pontos, equipe) à mais simples
DATA_SOURCES = ("jolpica", "openf1", "espn")
LABELS = {"jolpica": "Jolpica", "openf1": "OpenF1", "espn": "ESPN"}
ALIASES = {"ge": "globo", "ge.globo": "globo", "uol": "motorsport", "google_news": "google", "open_f1": "openf1"}

SESSION_KEYS = {
    SessionType.fp1: "FirstPractice",
    SessionType.fp2: "SecondPractice",
    SessionType.fp3: "ThirdPractice",
    SessionType.sprint_qualifying: "SprintQualifying",
    SessionType.sprint: "Sprint",
    SessionType.qualifying: "Qualifying",
}


class UnknownProvider(ValueError):
    """Nome de fonte inexistente."""


def parse_sources(raw: str | None = None) -> tuple[list[str], list[str]]:
    """'espn,google' -> (fontes de dados, fontes de notícias)."""
    names = [n.strip() for n in (raw or get_settings().weekend_provider).lower().split(",") if n.strip()]
    if not names or any(n in ("all", "multi", "todos") for n in names):
        return list(DATA_SOURCES), list(NEWS_SOURCES)
    names = [ALIASES.get(n, n) for n in names]
    unknown = [n for n in names if n not in DATA_SOURCES and n not in NEWS_SOURCES]
    if unknown:
        valid = ", ".join(dict.fromkeys(DATA_SOURCES + NEWS_SOURCES))
        raise UnknownProvider(f"Fonte desconhecida: {', '.join(unknown)}. Opções: {valid}, all")
    data = [n for n in DATA_SOURCES if n in names]
    return data or list(DATA_SOURCES), [n for n in NEWS_SOURCES if n in names]


def _data_provider(name: str) -> CalendarProvider:
    s = get_settings()
    if name == "espn":
        return EspnProvider(s.espn_api_url)
    if name == "openf1":
        return OpenF1Provider(s.openf1_base_url)
    return JolpicaProvider(s.jolpica_base_url)


def get_provider(name: str | None = None) -> CalendarProvider:
    """Uma única fonte de dados (a preferida entre as pedidas)."""
    return _data_provider(parse_sources(name)[0][0])


async def _first_calendar(names: list[str], fetch):
    """Tenta as fontes em ordem, começando pela ESPN, que publica o calendário seguinte mais cedo."""
    for name in sorted(names, key=lambda n: n != "espn"):
        try:
            result = await fetch(_data_provider(name))
            if result:
                return result
        except Exception as e:
            log.warning("Calendário: fonte %s falhou: %r", name, e)
    raise WeekendNotFound("Corrida não encontrada nas fontes consultadas")


async def get_next_weekend_info(provider_name: str | None = None) -> WeekendInfo:
    return await _first_calendar(parse_sources(provider_name)[0], lambda p: p.get_next_weekend())


async def get_current_weekend_info(provider_name: str | None = None) -> WeekendInfo:
    return await _first_calendar(parse_sources(provider_name)[0], lambda p: p.get_current_weekend())


async def get_schedule(provider_name: str | None = None) -> list[WeekendInfo]:
    return await _first_calendar(parse_sources(provider_name)[0], lambda p: p.get_current_schedule())


async def get_results(
    weekend: WeekendInfo, session: SessionType, names: list[str] | None = None
) -> tuple[list[SessionResultItem], str | None]:
    """Resultado da melhor fonte que já o publicou, e o nome dela."""
    names = names or list(DATA_SOURCES)
    answers = await asyncio.gather(
        *[_data_provider(n).get_session_results(weekend.season, weekend.round, session) for n in names],
        return_exceptions=True,
    )
    for name, answer in zip(names, answers):
        if isinstance(answer, BaseException):
            log.warning("Resultados: fonte %s falhou: %r", name, answer)
        elif answer:
            return answer, LABELS[name]
    return [], None


def _session_start(weekend: WeekendInfo, session: SessionType) -> datetime | None:
    if session == SessionType.race:
        return race_start(weekend)
    slot = weekend.sessions.get(SESSION_KEYS[session])
    if not slot or not slot.get("time"):
        return None
    return datetime.fromisoformat(f"{slot['date']}T{slot['time'].replace('Z', '')}").replace(tzinfo=timezone.utc)


async def _track_events(weekend: WeekendInfo, session: SessionType) -> list[str]:
    start = _session_start(weekend, session)
    if not start:
        return []
    try:
        return await OpenF1Provider(get_settings().openf1_base_url).get_track_events(start)
    except Exception as e:
        log.warning("Direção de prova indisponível: %r", e)
        return []


def _standings_block(standings: list[StandingItem]) -> str:
    lines = [f"Classificação atual do campeonato {standings[0].season} (pilotos):"]
    lines += [f"{s.position}. {s.driver}{f' ({s.team})' if s.team else ''} - {s.points} pts" for s in standings[:10]]
    return "\n".join(lines)


async def build_message(request: NotifyRequest) -> tuple[WeekendInfo, str]:
    """Reúne dados, campeonato, direção de prova e notícias em um texto factual."""
    data_names, news_names = parse_sources(request.provider)
    if request.year and request.round:
        year, round_ = request.year, request.round
        weekend = await _first_calendar(data_names, lambda p: p.get_weekend(year, round_))
    else:
        weekend = await _first_calendar(data_names, lambda p: p.get_current_weekend())

    results, source = await get_results(weekend, request.session_type, data_names)
    blocks = [build_raw_message(weekend, request.session_type, results)]
    if source:
        blocks[0] += f"\n(Fonte: {source})"

    if results and "openf1" in data_names:
        events = await _track_events(weekend, request.session_type)
        if events:
            blocks.append("Direção de prova (em inglês, oficial):\n" + "\n".join(f"- {e}" for e in events))

    standings = await get_standings()
    # ao pedir uma temporada antiga, a classificação atual só confundiria
    if standings and standings[0].season == weekend.season:
        blocks.append(_standings_block(standings))

    if news_names:
        news = await get_news(limit=8, sources=news_names)
        if news:
            lines = [f"- {n.title} ({n.source}){f': {n.summary}' if n.summary else ''}" for n in news]
            blocks.append("Notícias recentes:\n" + "\n".join(lines))

    return weekend, "\n\n".join(blocks)


async def process_weekend(request: NotifyRequest) -> NotifyResponse:
    weekend, raw_message = await build_message(request)

    enhanced, llm_model = raw_message, None
    if request.force_llm:
        enhanced, llm_model = await enhance(raw_message)

    dispatched: dict = {"email": None, "telegram": None, "reasons": {}}
    if request.dry_run:
        dispatched["reasons"]["dry_run"] = "dry_run=true, nenhum envio realizado"
    else:
        channels = request.channels or ["email", "telegram"]
        if "email" in channels:
            subject = f"[F1] {weekend.race_name} - {request.session_type.value}"
            ok, msg = await asyncio.to_thread(EmailNotifier().send, subject, enhanced)
            dispatched["email"], dispatched["reasons"]["email"] = ok, msg
        if "telegram" in channels:
            ok, msg = await TelegramNotifier().send(enhanced)
            dispatched["telegram"], dispatched["reasons"]["telegram"] = ok, msg

    return NotifyResponse(
        weekend=weekend,
        session_type=request.session_type,
        raw_message=raw_message,
        enhanced_message=enhanced,
        llm_used=llm_model is not None,
        llm_model=llm_model,
        dispatched=dispatched,
    )
