import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.routers.prediction import router as prediction_router
from app.routers.weekend import router as weekend_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # startup: inicia bot Telegram em background se configurado
    bot = None
    try:
        from app.services.bot_service import get_bot

        bot = get_bot()
        if bot.is_enabled():
            await bot.start()
            logger.info("Bot Telegram iniciado (polling)")
        else:
            logger.info("Bot Telegram desabilitado (sem BOT_TOKEN)")
    except Exception as e:
        logger.warning("Falha ao iniciar bot: %s", e)
    yield
    # shutdown
    if bot:
        try:
            await bot.stop()
        except Exception:
            pass


app = FastAPI(
    title="RaceHub - F1 API",
    description="API de Fórmula 1 com módulo de atualizações de fim de semana (treinos/sprint/quali/corrida) via Ollama Cloud + email/telegram + Motorsport (UOL/com)",
    version="0.3.0",
    lifespan=lifespan,
)

# Módulo isolado: fim de semana de corrida (não altera rotas existentes)
app.include_router(weekend_router)
app.include_router(prediction_router)


@app.get("/")
def home():
    return "Bem vindo ao F1 vrum"

@app.get("/ola")
def ola():
    return {"Message": "Olá da API"}

@app.get("/drivers")
def drivers():
    lista_drivers = ["Verstappen, Leclerc, Antonelli"]
    return lista_drivers

@app.get("/teams")
def teams():
    teams_list = ["RBR, Ferrari, Mclaren, Mercedes"]
    return teams_list

@app.get("/circuits")
def circuits():
    return ["Monza", "Interlagos", "Silverstone"]
