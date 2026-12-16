from datetime import datetime, timezone

from app.repositories.espn_provider import EspnProvider
from app.repositories.globo_provider import GloboProvider
from app.repositories.openf1_provider import OpenF1Provider, format_duration
from app.repositories.rss import parse_rss
from app.repositories.weekend_provider import pick_next, pick_recent
from app.schemas.weekend import WeekendInfo


def _weekend(round_: str, date: str) -> WeekendInfo:
    return WeekendInfo(
        season="2026", round=round_, race_name=f"GP {round_}", circuit_name="", locality="", country="",
        date=date, time="13:00:00Z",
    )


def _competition(abbr: str, state: str, date: str, drivers: list[str], period: int = 0) -> dict:
    return {
        "id": abbr,
        "date": date,
        "type": {"abbreviation": abbr},
        "status": {
            "period": period,
            "type": {"name": f"STATUS_{state}", "state": state, "completed": state == "post", "detail": state},
        },
        "competitors": [{"order": i, "athlete": {"displayName": d}} for i, d in enumerate(drivers, 1)],
    }


def test_calendar_selection():
    schedule = [_weekend("1", "2026-09-06"), _weekend("2", "2026-09-13")]
    during = datetime(2026, 9, 6, 14, tzinfo=timezone.utc)
    after = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
    assert pick_next(schedule, during).round == "1"
    assert pick_next(schedule, after).round == "2"
    assert pick_recent(schedule, after).round == "1"
    assert pick_recent(schedule, datetime(2026, 9, 11, tzinfo=timezone.utc)) is None
    assert pick_next(schedule, datetime(2026, 12, 1, tzinfo=timezone.utc)) is None


def test_espn_live_prefers_running_session():
    event = {
        "name": "GP",
        "competitions": [
            _competition("Qual", "post", "2026-12-05T14:00Z", ["A"]),
            _competition("Race", "in", "2026-12-06T13:00Z", ["Max", "Kimi"], period=12),
        ],
    }
    live = EspnProvider._parse_live({"events": [event]})
    assert (live.status, live.lap) == ("live", 12)
    assert [p.driver for p in live.positions] == ["Max", "Kimi"]
    event["competitions"].pop()
    assert EspnProvider._parse_live({"events": [event]}).status == "finished"
    assert EspnProvider._parse_live({"events": []}) is None


def test_openf1_results():
    drivers = [{"driver_number": n, "first_name": "P", "last_name": str(n), "team_name": "T"} for n in (1, 2, 3)]
    race = [
        {"driver_number": 3, "position": None, "points": 0.0, "dnf": True, "gap_to_leader": None, "duration": None},
        {"driver_number": 2, "position": 2, "points": 18.0, "gap_to_leader": 1.672, "duration": 5258.3},
        {"driver_number": 1, "position": 1, "points": 25.0, "gap_to_leader": 0, "duration": 5256.635},
    ]
    out = OpenF1Provider._parse_results(race, drivers)
    assert [(r.position, r.time, r.status) for r in out] == [
        ("1", "1:27:36.635", None), ("2", "+1.672", None), ("-", None, "DNF"),
    ]
    quali = [{"driver_number": 1, "position": 1, "duration": [84.5, 84.1, None], "gap_to_leader": [0, 0, None]}]
    assert OpenF1Provider._parse_results(quali, drivers)[0].time == "1:24.100"
    assert format_duration(59.9996) == "1:00.000"


def test_rss_strips_publisher_and_keeps_accents():
    xml = """<rss><channel><item><title>Antonelli vence na Itália - ge</title><link>https://x/1</link>
    <pubDate>Sat, 12 Dec 2026 14:17:58 GMT</pubDate><source url="https://ge.globo.com">ge</source></item>
    <item><title>Sem link</title></item></channel></rss>"""
    (news,) = parse_rss(xml, "Google")
    assert (news.title, news.source, news.link) == ("Antonelli vence na Itália", "ge", "https://x/1")


def test_globo_keeps_title_with_its_own_link():
    base = "https://ge.globo.com/motor/formula-1/noticia/2026/12"
    html = (
        '{"title":"Bloco sem link da página"}'
        f'{{"summary":"Fala \\"craques\\"","title":"Primeira notícia","type":"materia","url":"{base}/15/a.ghtml"}},"id":0'
        f'{{"summary":null,"title":"Segunda notícia","type":"materia","url":"{base}/16/b.ghtml","video":null}},'
        '"created":"2026-12-16T19:06:32.890Z"'
    )
    news = GloboProvider._parse_news(html)
    assert [(n.title, n.link[-7:]) for n in news] == [("Segunda notícia", "b.ghtml"), ("Primeira notícia", "a.ghtml")]
    assert news[1].summary == 'Fala "craques"'


def test_openf1_events_ignore_chequered_flag():
    messages = [
        {"category": "Flag", "flag": "CHEQUERED", "lap_number": 58, "message": "CHEQUERED FLAG"},
        {"category": "Flag", "flag": "RED", "lap_number": 3, "message": "RED FLAG"},
        {"category": "SafetyCar", "flag": None, "lap_number": 2, "message": "VSC DEPLOYED"},
        {"category": "Other", "flag": None, "lap_number": 1, "message": "RACE START"},
    ]
    assert OpenF1Provider._parse_events(messages) == ["Volta 3: RED FLAG", "Volta 2: VSC DEPLOYED"]
