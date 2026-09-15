"""
Schemas para módulo de predição (Random Forest).
O usuário treina o modelo; a API apenas consome.
"""

from pydantic import BaseModel, Field


class PredictionRequest(BaseModel):
    year: str = Field(description="Ano, ex: 2026")
    round: str = Field(description="Rodada, ex: 14")
    provider: str | None = Field(default="jolpica", description="Provider para buscar grid atual: jolpica|motorsport|all")
    top_k: int = Field(default=3, ge=1, le=10, description="Quantos pilotos retornar")


class PredictionResponse(BaseModel):
    year: str
    round: str
    race_name: str
    predicted_winner: str | None
    probabilities: list[dict]  # [{driver, team, prob}]
    model_info: dict
    note: str | None = None


class DatasetInfo(BaseModel):
    years: list[str]
    total_races: int
    total_rows: int
    columns: list[str]
    preview: list[dict]
    files: dict  # {csv: path, json: path}


class FeatureRow(BaseModel):
    year: str
    round: str
    race_name: str
    circuit: str
    driver: str
    team: str
    grid_position: int | None  # quali pos
    qualifying_time: str | None  # Q3
    championship_points_before: int | None
    championship_position_before: int | None
    avg_finish_last5: float | None
    wins_season: int | None
    podiums_season: int | None
    result_position: int | None  # label: posição final na corrida
    is_winner: int  # 1 se venceu
    date: str
