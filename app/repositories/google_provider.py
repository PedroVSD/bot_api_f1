"""Google Notícias — feed RSS de busca, com manchetes de vários veículos."""

from app.core.http import get_text
from app.repositories.rss import parse_rss
from app.schemas.weekend import NewsItem

GOOGLE_NEWS_URL = "https://news.google.com/rss/search"
# fora: formula1.com (no feed traz perfis fixos, não notícias) e redes sociais (posts sem apuração)
DEFAULT_QUERY = '(intitle:"Fórmula 1" OR intitle:F1) -site:formula1.com -site:facebook.com -site:x.com -site:instagram.com -site:youtube.com when:3d'


class GoogleNewsProvider:
    def __init__(self, url: str = GOOGLE_NEWS_URL, query: str = DEFAULT_QUERY):
        self.url = url
        self.query = query

    async def get_news(self, limit: int = 10) -> list[NewsItem]:
        xml = await get_text(self.url, {"q": self.query, "hl": "pt-BR", "gl": "BR", "ceid": "BR:pt-419"})
        # o feed vem por relevância, e a descrição só repete o título
        news = parse_rss(xml, "Google Notícias", with_summary=False)
        news.sort(key=lambda n: n.published.timestamp() if n.published else 0, reverse=True)
        return news[:limit]
