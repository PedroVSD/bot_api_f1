from fastapi import APIRouter, Query

from app.schemas.weekend import NotifyRequest, NotifyResponse, SessionType, WeekendInfo
from app.services.weekend_service import get_next_weekend_info, get_schedule, process_weekend

router = APIRouter(prefix="/weekend", tags=["Weekend - Fim de semana de corrida"])


@router.get("/next", summary="Próximo fim de semana (calendário)", response_model=WeekendInfo)
async def next_weekend(
    provider: str | None = Query(None, description="Provider: jolpica, espn, globo, openf1, motorsport, all"),
):
    """
    Retorna a próxima corrida do calendário.
    Fonte padrão Jolpica, alternativas espn/globo/openf1/motorsport/all via ?provider=motorsport
    """
    return await get_next_weekend_info(provider)


@router.get("/schedule", summary="Calendário completo da temporada", response_model=list[WeekendInfo])
async def schedule(
    provider: str | None = Query(None, description="Provider: jolpica, espn, globo, openf1, motorsport, all"),
):
    """Calendário completo da temporada atual."""
    return await get_schedule(provider)


@router.get("/preview", summary="Prévia da mensagem (sem LLM/ sem envio)")
async def preview(
    session_type: SessionType = Query(..., description="Sessão: fp1, fp2, fp3, qualifying, sprint, race"),
    year: str | None = Query(None, description="Ano, ex: 2025. Default = temporada atual/próxima corrida"),
    round: str | None = Query(None, description="Rodada, ex: 1. Default = próxima corrida"),
    provider: str | None = Query(None, description="Provider: jolpica, espn, globo, openf1, motorsport, all (multi-fonte)"),
):
    """Gera a mensagem bruta (factual) para uma sessão, sem passar pela LLM e sem notificar."""
    req = NotifyRequest(session_type=session_type, year=year, round=round, dry_run=True, force_llm=False, provider=provider)
    result = await process_weekend(req)
    return {
        "weekend": result.weekend,
        "session_type": result.session_type,
        "raw_message": result.raw_message,
        "provider": provider or "jolpica",
    }


@router.post("/notify", summary="Pipeline completo: ingest -> LLM -> email/telegram", response_model=NotifyResponse)
async def notify(request: NotifyRequest):
    """
    Pipeline completo:

    1. **Ingest**: busca dados da sessão em APIs/sites de esporte (Jolpica F1 por padrão)
    2. **LLM**: envia o texto bruto para Ollama Cloud para reescrita/editar a mensagem (se OLLAMA_API_KEY configurada)
    3. **Notify**: envia por email e/ou Telegram (se SMTP/Telegram configurados)

    - `dry_run=true` -> não envia, só retorna `enhanced_message`
    - `channels` -> filtrar ["email"] ou ["telegram"]
    - `force_llm=false` -> pula LLM
    """
    return await process_weekend(request)


@router.get("/health", summary="Verifica configuração dos canais")
async def health():
    from app.core.config import get_settings
    from app.core.timezone import get_local_tz
    from app.services.bot_service import get_bot

    s = get_settings()
    bot = get_bot()
    try:
        tz = str(get_local_tz().key)  # type: ignore
    except Exception:
        tz = "UTC"
    return {
        "ingest_provider": s.weekend_provider,
        "providers": {
            "jolpica": s.jolpica_base_url,
            "espn": {"classificacao": s.espn_classificacao_url, "f1": s.espn_f1_url},
            "globo": {"home": s.globo_home_url, "calendario": s.globo_calendario_url},
            "openf1": s.openf1_base_url,
            "motorsport": {
                "news": s.motorsport_news_url,
                "uol": s.motorsport_uol_url,
                "standings": s.motorsport_standings_url,
                "schedule": s.motorsport_schedule_url,
            },
        },
        "timezone": {"local": tz},
        "ollama": {
            "configured": s.has_ollama_config(),
            "model": s.ollama_model,
            "base_url": s.ollama_base_url,
        },
        "email": {
            "configured": s.has_email_config(),
            "host": s.smtp_host,
            "to": s.smtp_to,
        },
        "telegram": {
            "configured": s.has_telegram_config(),
            "chat_id": s.telegram_chat_id,
            "bot_enabled": bot.is_enabled(),
            "bot_running": bool(bot._running) if hasattr(bot, "_running") else False,
            "commands": ["/news", "/race", "/quali", "/driver <nome>", "/drivers", "/help"],
        },
    }


# --- Endpoints extras para bot / debug (também usáveis via HTTP) ---


@router.get("/news", summary="Notícias F1 (Motorsport UOL + Motorsport.com)")
async def news(limit: int = Query(8, ge=1, le=20, description="Quantidade de notícias")):
    """Retorna últimas notícias combinadas UOL + Motorsport.com."""
    from app.repositories.motorsport_provider import MotorsportProvider

    mp = MotorsportProvider()
    data = await mp.get_news(limit=limit)
    return {"count": len(data), "news": data}


@router.get("/standings", summary="Pontuação campeonato 2026 (Motorsport standings)")
async def standings():
    """Retorna classificação atual do campeonato."""
    from app.repositories.motorsport_provider import MotorsportProvider

    mp = MotorsportProvider()
    data = await mp.get_standings()
    return {"count": len(data), "standings": data}


@router.get("/bot-info", summary="Info do bot Telegram")
async def bot_info():
    from app.services.bot_service import FOCUS_DRIVERS, get_bot
    from app.core.timezone import get_local_tz

    bot = get_bot()
    return {
        "enabled": bot.is_enabled(),
        "running": bool(bot._running) if hasattr(bot, "_running") else False,
        "focus_drivers": FOCUS_DRIVERS,
        "timezone": str(get_local_tz().key) if hasattr(get_local_tz(), "key") else "UTC",
        "commands": ["/news", "/race", "/quali", "/driver", "/drivers", "/help"],
    }
