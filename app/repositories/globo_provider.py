"""ge.globo — notícias extraídas do JSON embutido na página de Fórmula 1."""

import json
import re
from datetime import datetime

from app.core.http import get_text
from app.schemas.weekend import NewsItem

GE_HOME_URL = "https://ge.globo.com/motor/formula-1/"

_STRING = r'"((?:[^"\\]|\\.)*)"'
# resumo, título e link são lidos do mesmo objeto, para nunca trocar o link de uma notícia
_ARTICLE = re.compile(
    rf'"summary":(?:{_STRING}|null),"title":{_STRING},"type":"[^"]*",'
    r'"url":"(https://ge\.globo\.com/motor/formula-1/[^"]*?/(\d{4})/(\d{2})/(\d{2})/[^"]+)"'
    r'(?:,"video":null)?\}(?:,"created":"([^"]+)")?'
)


def _unescape(value: str) -> str:
    return json.loads(f'"{value}"').strip()


class GloboProvider:
    def __init__(self, home_url: str = GE_HOME_URL):
        self.home_url = home_url

    async def get_news(self, limit: int = 10) -> list[NewsItem]:
        return self._parse_news(await get_text(self.home_url))[:limit]

    @staticmethod
    def _parse_news(html: str) -> list[NewsItem]:
        found: dict[str, NewsItem] = {}
        for m in _ARTICLE.finditer(html):
            summary, title, link, year, month, day, created = m.groups()
            if link in found:
                continue
            published = created or f"{year}-{month}-{day}T12:00:00Z"
            found[link] = NewsItem(
                title=_unescape(title),
                link=link,
                source="ge.globo",
                published=datetime.fromisoformat(published.replace("Z", "+00:00")),
                summary=_unescape(summary) if summary else None,
            )
        return sorted(found.values(), key=lambda n: n.published.timestamp() if n.published else 0, reverse=True)
