import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.repositories.weekend_provider import WeekendNotFound
from app.routers.prediction import router as prediction_router
from app.routers.weekend import router as weekend_router
from app.services.bot_service import get_bot
from app.services.weekend_service import UnknownProvider

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    bot = get_bot()
    if not bot.is_enabled():
        logger.info("Bot Telegram desabilitado (sem TELEGRAM_BOT_TOKEN)")
    await bot.start()
    yield
    await bot.stop()


app = FastAPI(
    title="RaceHub - F1 API",
    description="Notícias, calendário, resultados e acompanhamento ao vivo da Fórmula 1",
    version="0.4.0",
    lifespan=lifespan,
)

app.include_router(weekend_router)
app.include_router(prediction_router)


@app.exception_handler(WeekendNotFound)
async def weekend_not_found(request: Request, exc: WeekendNotFound):
    return JSONResponse({"detail": str(exc)}, status_code=404)


@app.exception_handler(UnknownProvider)
async def unknown_provider(request: Request, exc: UnknownProvider):
    return JSONResponse({"detail": str(exc)}, status_code=400)


@app.get("/")
def home():
    return {"name": "RaceHub", "docs": "/docs"}
