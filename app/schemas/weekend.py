from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class SessionType(str, Enum):
    fp1 = "fp1"
    fp2 = "fp2"
    fp3 = "fp3"
    qualifying = "qualifying"
    sprint_qualifying = "sprint_qualifying"
    sprint = "sprint"
    race = "race"


# Mapeamento amigável para exibição
SESSION_LABELS: dict[SessionType, str] = {
    SessionType.fp1: "Treino Livre 1",
    SessionType.fp2: "Treino Livre 2",
    SessionType.fp3: "Treino Livre 3",
    SessionType.qualifying: "Qualificação",
    SessionType.sprint_qualifying: "Qualificação Sprint",
    SessionType.sprint: "Sprint",
    SessionType.race: "Corrida",
}

# Chaves de WeekendInfo.sessions, na ordem em que as sessões acontecem
SESSION_KEY_LABELS: dict[str, str] = {
    "FirstPractice": "Treino Livre 1",
    "SecondPractice": "Treino Livre 2",
    "ThirdPractice": "Treino Livre 3",
    "SprintQualifying": "Qualificação Sprint",
    "Sprint": "Sprint",
    "Qualifying": "Qualificação",
}


class SessionResultItem(BaseModel):
    position: str
    driver: str  # ex: "Max Verstappen"
    team: str
    time: str | None = None
    points: str | None = None
    status: str | None = None


class WeekendInfo(BaseModel):
    season: str
    round: str
    race_name: str
    circuit_name: str
    locality: str
    country: str
    date: str
    time: str | None = None
    sessions: dict = Field(default_factory=dict)  # chaves de SESSION_KEY_LABELS -> {date, time} em UTC


class StandingItem(BaseModel):
    """Posição de um piloto no campeonato."""

    position: str
    driver: str
    points: str
    team: str = ""
    wins: str | None = None
    number: str | None = None
    nationality: str | None = None
    season: str


class NewsItem(BaseModel):
    title: str
    link: str
    source: str
    published: datetime | None = None
    summary: str | None = None


class LiveSession(BaseModel):
    id: str
    status: Literal["live", "finished", "scheduled"]
    race_name: str
    session_type: SessionType
    session_label: str
    start: datetime
    lap: int | None = None
    detail: str | None = None
    positions: list[SessionResultItem] = Field(default_factory=list)
    track_events: list[str] = Field(default_factory=list)  # direção de prova (OpenF1)


class NotifyRequest(BaseModel):
    session_type: SessionType = Field(description="Sessão do fim de semana para notificar")
    year: str | None = Field(default=None, description="Ano da temporada, default = atual")
    round: str | None = Field(default=None, description="Rodada, default = corrida recente (até 3 dias) ou próxima")
    dry_run: bool = Field(default=False, description="Se true, não envia email/telegram, só retorna mensagem")
    force_llm: bool = Field(
        default=True, description="Se true, reescreve com a LLM configurada; se false, usa mensagem bruta"
    )
    channels: list[str] | None = Field(
        default=None, description="Canais: email, telegram. Default = todos configurados"
    )
    provider: str | None = Field(
        default=None,
        description="Fontes separadas por vírgula. Dados: jolpica, espn, openf1. Notícias: google, espn, globo, motorsport. 'all' usa todas",
    )


class NotifyResponse(BaseModel):
    weekend: WeekendInfo
    session_type: SessionType
    raw_message: str
    enhanced_message: str
    llm_used: bool
    llm_model: str | None = None
    dispatched: dict  # ex: {"email": true, "telegram": false, "reasons": {...}}
