"""Motorsport.com (edição UOL) — feed RSS oficial. As páginas HTML recusam robôs (403)."""

from app.core.http import get_text
from app.repositories.rss import parse_rss
from app.schemas.weekend import NewsItem

MOTORSPORT_RSS_URL = "https://motorsport.uol.com.br/rss/f1/news/"


class MotorsportProvider:
    def __init__(self, rss_url: str = MOTORSPORT_RSS_URL):
        self.rss_url = rss_url

    async def get_news(self, limit: int = 10) -> list[NewsItem]:
        return parse_rss(await get_text(self.rss_url), "Motorsport UOL")[:limit]
