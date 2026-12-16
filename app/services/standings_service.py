"""Classificação do campeonato: pontos da ESPN, com equipe/número/vitórias da Jolpica."""

import asyncio
import difflib
import logging

from app.core.config import get_settings
from app.core.text import normalize
from app.repositories.espn_provider import EspnProvider
from app.repositories.weekend_provider import JolpicaProvider
from app.schemas.weekend import StandingItem

log = logging.getLogger(__name__)


def _surname(driver: str) -> str:
    # as fontes divergem no prenome ("Kimi" x "Andrea Kimi"), não no sobrenome
    return normalize(driver).split()[-1]


def merge_standings(espn: list[StandingItem], jolpica: list[StandingItem]) -> list[StandingItem]:
    if not espn:
        return jolpica
    details = {_surname(s.driver): s for s in jolpica if s.season == espn[0].season}
    out = []
    for s in espn:
        extra = details.get(_surname(s.driver))
        if extra:
            s = s.model_copy(update=extra.model_dump(include={"team", "wins", "number", "nationality"}))
        out.append(s)
    return out


async def get_standings() -> list[StandingItem]:
    s = get_settings()
    results = await asyncio.gather(
        EspnProvider(s.espn_api_url).get_standings(),
        JolpicaProvider(s.jolpica_base_url).get_standings(),
        return_exceptions=True,
    )
    tables = []
    for name, result in zip(("espn", "jolpica"), results):
        if isinstance(result, BaseException):
            log.warning("Classificação: fonte %s falhou: %r", name, result)
            result = []
        tables.append(result)
    return merge_standings(*tables)


def find_driver(standings: list[StandingItem], name: str) -> StandingItem | None:
    """Procura por nome, sobrenome ou número, tolerando erro de digitação ('Bortoletto')."""
    query = normalize(name)
    if not query:
        return None
    for s in standings:
        if query == s.number or f" {query} " in f" {normalize(s.driver)} ":
            return s
    surnames = {_surname(s.driver): s for s in standings}
    close = difflib.get_close_matches(query.split()[-1], surnames, n=1, cutoff=0.8)
    return surnames[close[0]] if close else None
