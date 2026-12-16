"""Leitura de feeds RSS."""

import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from app.core.text import strip_html
from app.schemas.weekend import NewsItem


def parse_rss(xml: str, source: str, with_summary: bool = True) -> list[NewsItem]:
    """Cada <item> vira uma notícia. Se o item declara <source>, ele prevalece sobre `source`."""
    out = []
    for item in ET.fromstring(xml.encode("utf-8")).iter("item"):
        title, link = (item.findtext("title") or "").strip(), (item.findtext("link") or "").strip()
        if not title or not link:
            continue
        publisher = (item.findtext("source") or "").strip()
        # o Google acrescenta " - Veículo" ao título
        title = title.removesuffix(f" - {publisher}") if publisher else title
        published = item.findtext("pubDate")
        out.append(
            NewsItem(
                title=title,
                link=link,
                source=publisher or source,
                published=parsedate_to_datetime(published) if published else None,
                summary=strip_html(item.findtext("description") or "") or None if with_summary else None,
            )
        )
    return out
