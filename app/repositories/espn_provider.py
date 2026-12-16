"""
ESPN — API JSON pública usada pelo próprio site (não documentada oficialmente).

  scoreboard  -> calendário, resultado por sessão e sessão em andamento
  standings   -> classificação do campeonato
  news        -> notícias em PT-BR

A ESPN informa a ordem dos pilotos, mas não equipe nem tempos.
"""

import time as time_module
from datetime import datetime, timezone

from app.core.http import get_json
from app.repositories.weekend_provider import CalendarProvider, WeekendNotFound
from app.schemas.weekend import (
    SESSION_LABELS,
    LiveSession,
    NewsItem,
    SessionResultItem,
    SessionType,
    StandingItem,
    WeekendInfo,
)

ESPN_API_URL = "https://site.api.espn.com/apis"
SEASON_CACHE_SECONDS = 60  # a temporada inteira pesa ~900 KB

# abreviação ESPN -> (tipo, chave usada em WeekendInfo.sessions)
SESSIONS = {
    "FP1": (SessionType.fp1, "FirstPractice"),
    "FP2": (SessionType.fp2, "SecondPractice"),
    "FP3": (SessionType.fp3, "ThirdPractice"),
    "SS": (SessionType.sprint_qualifying, "SprintQualifying"),
    "SR": (SessionType.sprint, "Sprint"),
    "Qual": (SessionType.qualifying, "Qualifying"),
    "Race": (SessionType.race, "Race"),
}

_season_cache: dict[str, tuple[float, list[dict]]] = {}


def _parse_date(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _is_cancelled(item: dict) -> bool:
    return item["status"]["type"]["name"] in ("STATUS_CANCELED", "STATUS_POSTPONED")


def _session_type(competition: dict) -> SessionType | None:
    return SESSIONS.get(competition["type"]["abbreviation"], (None, None))[0]


def _positions(competition: dict) -> list[SessionResultItem]:
    competitors = sorted(competition.get("competitors", []), key=lambda c: c.get("order", 999))
    return [
        SessionResultItem(position=str(c.get("order", "")), driver=c["athlete"]["displayName"], team="")
        for c in competitors
    ]


class EspnProvider(CalendarProvider):
    def __init__(self, api_url: str = ESPN_API_URL):
        self.api_url = api_url.rstrip("/")

    # ---------- calendário / resultados ----------

    async def _season_events(self, year: str) -> list[dict]:
        """Etapas válidas do ano, em ordem (as canceladas não contam como rodada)."""
        cached = _season_cache.get(year)
        if cached and time_module.monotonic() - cached[0] < SEASON_CACHE_SECONDS:
            return cached[1]
        data = await get_json(f"{self.api_url}/site/v2/sports/racing/f1/scoreboard", {"dates": year})
        events = sorted((e for e in data.get("events", []) if not _is_cancelled(e)), key=lambda e: e["date"])
        _season_cache[year] = (time_module.monotonic(), events)
        return events

    @staticmethod
    def _parse_event(event: dict, round_: int) -> WeekendInfo:
        sessions = {}
        for c in event["competitions"]:
            key = SESSIONS.get(c["type"]["abbreviation"], (None, None))[1]
            if key:
                start = _parse_date(c["date"])
                sessions[key] = {"date": start.strftime("%Y-%m-%d"), "time": start.strftime("%H:%M:%SZ")}
        race = sessions.pop("Race", None) or {"date": event["date"][:10], "time": None}
        circuit = event.get("circuit", {})
        address = circuit.get("address", {})
        return WeekendInfo(
            season=str(event["season"]["year"]),
            round=str(round_),
            race_name=event["name"],
            circuit_name=circuit.get("fullName", ""),
            locality=address.get("city", ""),
            country=address.get("country", ""),
            date=race["date"],
            time=race["time"],
            sessions=sessions,
        )

    async def get_schedule(self, year: str) -> list[WeekendInfo]:
        return [self._parse_event(e, i) for i, e in enumerate(await self._season_events(year), start=1)]

    async def get_session_results(self, year: str, round: str, session: SessionType) -> list[SessionResultItem]:
        events = await self._season_events(year)
        if not round.isdigit() or not 1 <= int(round) <= len(events):
            raise WeekendNotFound(f"Corrida não encontrada na ESPN: {year} rodada {round}")
        for c in events[int(round) - 1]["competitions"]:
            # só sessão encerrada é resultado; em andamento é assunto do get_live
            if _session_type(c) == session and c["status"]["type"]["completed"]:
                return _positions(c)
        return []

    # ---------- ao vivo ----------

    async def get_live(self) -> LiveSession | None:
        """Sessão em andamento; se não houver, a última encerrada do fim de semana em destaque."""
        data = await get_json(f"{self.api_url}/site/v2/sports/racing/f1/scoreboard")
        return self._parse_live(data)

    @staticmethod
    def _parse_live(data: dict) -> LiveSession | None:
        sessions = [
            (event, c)
            for event in data.get("events", [])
            for c in event["competitions"]
            if _session_type(c) and not _is_cancelled(c)
        ]
        by_state = {
            state: sorted((s for s in sessions if s[1]["status"]["type"]["state"] == state), key=lambda s: s[1]["date"])
            for state in ("in", "post", "pre")
        }
        if by_state["in"]:
            status, (event, c) = "live", by_state["in"][-1]
        elif by_state["post"]:
            status, (event, c) = "finished", by_state["post"][-1]
        elif by_state["pre"]:
            status, (event, c) = "scheduled", by_state["pre"][0]
        else:
            return None
        session = _session_type(c)
        assert session is not None
        is_race = session in (SessionType.race, SessionType.sprint)
        return LiveSession(
            id=c["id"],
            status=status,
            race_name=event["name"],
            session_type=session,
            session_label=SESSION_LABELS[session],
            start=_parse_date(c["date"]),
            lap=(c["status"].get("period") or None) if is_race else None,
            detail=c["status"]["type"].get("detail"),
            positions=_positions(c),
        )

    # ---------- campeonato ----------

    async def get_standings(self) -> list[StandingItem]:
        return self._parse_standings(await get_json(f"{self.api_url}/v2/sports/racing/f1/standings"))

    @staticmethod
    def _parse_standings(data: dict) -> list[StandingItem]:
        for group in data.get("children", []):
            table = group["standings"]
            if not table["entries"] or "athlete" not in table["entries"][0]:
                continue  # construtores
            out = []
            for entry in table["entries"]:
                stats = {s["name"]: s.get("displayValue") for s in entry["stats"]}
                out.append(
                    StandingItem(
                        position=stats.get("rank") or "",
                        driver=entry["athlete"]["displayName"],
                        points=stats.get("championshipPts") or "0",
                        season=str(table["season"]),
                    )
                )
            return out
        return []

    # ---------- notícias ----------

    async def get_news(self, limit: int = 10) -> list[NewsItem]:
        data = await get_json(
            f"{self.api_url}/site/v2/sports/racing/f1/news", {"lang": "pt", "region": "br", "limit": 30}
        )
        return self._parse_news(data)[:limit]

    @staticmethod
    def _parse_news(data: dict) -> list[NewsItem]:
        out = []
        for a in data.get("articles", []):
            link = a.get("links", {}).get("web", {}).get("href")
            if a.get("type") == "Media" or not link:  # vídeos misturam outras categorias
                continue
            published = a.get("published")
            out.append(
                NewsItem(
                    title=a["headline"],
                    link=link,
                    source="ESPN",
                    published=_parse_date(published) if published else None,
                    summary=a.get("description"),
                )
            )
        return sorted(out, key=lambda n: n.published or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
