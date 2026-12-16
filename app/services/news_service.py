"""Junta as notícias de todas as fontes, sem repetição e da mais nova para a mais antiga."""

import asyncio
import logging

from app.core.config import get_settings
from app.core.text import normalize
from app.repositories.espn_provider import EspnProvider
from app.repositories.globo_provider import GloboProvider
from app.repositories.google_provider import GoogleNewsProvider
from app.repositories.motorsport_provider import MotorsportProvider
from app.schemas.weekend import NewsItem

log = logging.getLogger(__name__)

# O Google fica por último: na repetição, vale o link direto do veículo
NEWS_SOURCES = ("espn", "globo", "motorsport", "google")


def _provider(name: str):
    s = get_settings()
    return {
        "espn": lambda: EspnProvider(s.espn_api_url),
        "globo": lambda: GloboProvider(s.globo_home_url),
        "motorsport": lambda: MotorsportProvider(s.motorsport_rss_url),
        "google": lambda: GoogleNewsProvider(query=s.google_news_query),
    }[name]()


def merge_news(batches: list[list[NewsItem]], limit: int) -> list[NewsItem]:
    unique: dict[str, NewsItem] = {}
    for item in (n for batch in batches for n in batch):
        unique.setdefault(normalize(item.title), item)
    ordered = sorted(unique.values(), key=lambda n: n.published.timestamp() if n.published else 0, reverse=True)
    return ordered[:limit]


async def get_news(limit: int = 8, sources: tuple[str, ...] | list[str] = NEWS_SOURCES) -> list[NewsItem]:
    names = [n for n in NEWS_SOURCES if n in sources]
    results = await asyncio.gather(*[_provider(n).get_news(limit) for n in names], return_exceptions=True)
    batches = []
    for name, result in zip(names, results):
        if isinstance(result, BaseException):
            log.warning("Notícias: fonte %s falhou: %r", name, result)
        else:
            batches.append(result)
    return merge_news(batches, limit)
