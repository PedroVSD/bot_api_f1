import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from app.core.config import get_settings
from app.core.timezone import get_local_tz
from app.schemas.weekend import (
    LiveSession,
    NewsItem,
    NotifyRequest,
    NotifyResponse,
    SessionType,
    StandingItem,
    WeekendInfo,
)
from app.services import live_service, news_service, standings_service
from app.services.bot_service import COMMANDS, FOCUS_DRIVERS, get_bot
from app.services.llm_service import configured_clients
from app.services.weekend_service import (
    build_message,
    get_next_weekend_info,
    get_schedule,
    parse_sources,
    process_weekend,
)

router = APIRouter(prefix="/weekend", tags=["Weekend - Fim de semana de corrida"])

PROVIDER_HELP = "Dados: jolpica, espn, openf1. Notícias: google, espn, globo, motorsport. Aceita lista com vírgula ou 'all'"


def require_api_key(x_api_key: str | None = Header(None)) -> None:
    expected = get_settings().notify_api_key
    if not expected:
        raise HTTPException(503, "Defina NOTIFY_API_KEY no .env para habilitar este endpoint")
    if not secrets.compare_digest((x_api_key or "").encode(), expected.encode()):
        raise HTTPException(401, "Header X-API-Key ausente ou inválido")


@router.get("/next", summary="Próxima corrida", response_model=WeekendInfo)
async def next_weekend(provider: str | None = Query(None, description=PROVIDER_HELP)):
    return await get_next_weekend_info(provider or "all")


@router.get("/schedule", summary="Calendário da temporada", response_model=list[WeekendInfo])
async def schedule(provider: str | None = Query(None, description=PROVIDER_HELP)):
    return await get_schedule(provider or "all")


@router.get("/live", summary="Sessão ao vivo (ou a última encerrada)", response_model=LiveSession | None)
async def live():
    """Posições da ESPN. As mensagens da direção de prova (OpenF1) só aparecem ~30 min após a sessão."""
    return await live_service.get_live()


@router.get("/news", summary="Notícias (Google, ESPN, ge.globo, Motorsport)", response_model=list[NewsItem])
async def news(limit: int = Query(8, ge=1, le=20, description="Quantidade de notícias")):
    return await news_service.get_news(limit)


@router.get("/standings", summary="Classificação do campeonato", response_model=list[StandingItem])
async def standings():
    return await standings_service.get_standings()


@router.get("/preview", summary="Texto bruto que iria para a LLM (não envia nada)")
async def preview(
    session_type: SessionType = Query(..., description="Sessão"),
    year: str | None = Query(None, description="Ano, ex: 2026"),
    round: str | None = Query(None, description="Rodada. Default = corrida recente ou próxima"),
    provider: str | None = Query(None, description=PROVIDER_HELP),
):
    weekend, raw_message = await build_message(
        NotifyRequest(session_type=session_type, year=year, round=round, provider=provider)
    )
    return {"weekend": weekend, "session_type": session_type, "raw_message": raw_message}


@router.post(
    "/notify",
    summary="Fontes -> LLM -> e-mail/Telegram",
    response_model=NotifyResponse,
    dependencies=[Depends(require_api_key)],
)
async def notify(request: NotifyRequest):
    """
    Exige o header `X-API-Key` (valor de `NOTIFY_API_KEY`).

    - `dry_run=true`: não envia, só retorna a mensagem
    - `channels`: filtra ["email"] ou ["telegram"]
    - `force_llm=false`: pula a LLM
    """
    return await process_weekend(request)


@router.get("/health", summary="Configuração dos canais e do bot")
async def health():
    s = get_settings()
    bot = get_bot()
    data_sources, news_sources = parse_sources()
    return {
        "sources": {"data": data_sources, "news": news_sources},
        "timezone": str(get_local_tz()),
        "llm": [c.model for c in configured_clients()],
        "email": {"configured": s.has_email_config()},
        "notify_enabled": bool(s.notify_api_key),
        "telegram": {
            "configured": s.has_telegram_config(),
            "bot_enabled": bot.is_enabled(),
            "bot_running": bot.is_running(),
            "commands": [f"/{name}" for name, _ in COMMANDS],
            "focus_drivers": FOCUS_DRIVERS,
        },
    }
