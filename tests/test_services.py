from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app
from app.schemas.weekend import LiveSession, NewsItem, SessionResultItem, SessionType, StandingItem
from app.services.live_service import LiveTracker
from app.services.news_service import merge_news
from app.services.notify_service import _markdown_to_telegram_markdownv2, split_message
from app.services.standings_service import find_driver, merge_standings
from app.services.weekend_service import UnknownProvider, parse_sources


def _live(status: str, drivers: str, lap: int | None = None) -> LiveSession:
    return LiveSession(
        id="1", status=status, race_name="GP", session_type=SessionType.race, session_label="Corrida",
        start=datetime(2026, 12, 6, 13, tzinfo=timezone.utc), lap=lap, detail=f"Lap {lap}",
        positions=[SessionResultItem(position=str(i), driver=d, team="") for i, d in enumerate(drivers, 1)],
    )


def test_tracker_reports_only_changes():
    tracker = LiveTracker()
    tracker.prime(_live("scheduled", ""))
    assert "começou" in tracker.update(_live("live", "ABCD", 1))
    assert tracker.update(_live("live", "ABCD", 2)) is None
    assert tracker.update(_live("live", "ABDC", 3)).startswith("🔄")
    assert tracker.update(_live("live", "ABDC", 4)) is None
    assert "Parcial" in tracker.update(_live("live", "ABDC", 11))
    assert "encerrada" in tracker.update(_live("finished", "ABDC"))
    assert tracker.update(_live("finished", "ABDC")) is None


def test_standings_merge_and_search():
    espn = [StandingItem(position="1", driver="Kimi Antonelli", points="442", season="2026"),
            StandingItem(position="14", driver="Gabriel Bortoleto", points="15", season="2026")]
    jolpica = [StandingItem(position="1", driver="Andrea Kimi Antonelli", points="417", team="Mercedes",
                            number="12", season="2026")]
    merged = merge_standings(espn, jolpica)
    assert (merged[0].driver, merged[0].points, merged[0].team) == ("Kimi Antonelli", "442", "Mercedes")
    assert merge_standings([], jolpica) == jolpica
    assert find_driver(merged, "12") is merged[0]
    assert find_driver(merged, "bortoletto") is merged[1]
    assert find_driver(merged, "Senna") is None


def test_news_dedup_prefers_direct_link():
    direct = NewsItem(title="Ferrari: novo chefe!", link="direct", source="ge",
                      published=datetime(2026, 12, 1, tzinfo=timezone.utc))
    google = direct.model_copy(update={"title": "Ferrari - novo chefe", "link": "google"})
    newer = NewsItem(title="Outra", link="x", source="ESPN", published=datetime(2026, 12, 2, tzinfo=timezone.utc))
    assert [n.link for n in merge_news([[direct], [newer, google]], 5)] == ["x", "direct"]


def test_parse_sources():
    assert parse_sources("espn,google") == (["espn"], ["espn", "google"])
    assert parse_sources("google")[0] == ["jolpica", "openf1", "espn"]
    with pytest.raises(UnknownProvider):
        parse_sources("xpto")


def test_markdown_and_split():
    assert _markdown_to_telegram_markdownv2("_Fonte: x._") == r"_Fonte: x\._"
    assert _markdown_to_telegram_markdownv2("https://e/_/id/1_a") == r"https://e/\_/id/1\_a"
    text = "\n".join(["linha"] * 1000)
    chunks = split_message(text)
    assert len(chunks) == 2 and "\n".join(chunks) == text
    assert [len(c) for c in split_message("x" * 25, limit=10)] == [10, 10, 5]


def test_notify_requires_key(monkeypatch):
    client = TestClient(app)  # sem "with": não dispara o lifespan, logo não liga o bot
    body = {"session_type": "race"}
    monkeypatch.setattr(get_settings(), "notify_api_key", None)
    assert client.post("/weekend/notify", json=body).status_code == 503
    monkeypatch.setattr(get_settings(), "notify_api_key", "segredo")
    assert client.post("/weekend/notify", json=body).status_code == 401
    assert client.post("/weekend/notify", json=body, headers={"X-API-Key": "errada"}).status_code == 401
    assert client.get("/weekend/next", params={"provider": "xpto"}).status_code == 400
