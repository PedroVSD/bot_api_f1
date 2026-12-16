"""Utilitários de texto."""

import html
import re
import unicodedata


def normalize(text: str) -> str:
    """Minúsculas, sem acentos nem pontuação — para comparar nomes e títulos."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", ascii_text.lower()).split())


def strip_html(text: str, limit: int = 300) -> str:
    """Remove tags/entidades e limita o tamanho."""
    plain = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    plain = " ".join(plain.split())
    return plain if len(plain) <= limit else plain[:limit].rsplit(" ", 1)[0] + "…"
