"""
OpenF1 — https://openf1.org (cronometragem e mensagens da direção de prova).

O plano gratuito só libera cada sessão cerca de 30 min depois do fim; durante a sessão
a API recusa o acesso e os métodos daqui devolvem lista vazia.
"""

import asyncio
import re
from datetime import datetime, timedelta

import httpx

from app.core.http import get_json
from app.repositories.weekend_provider import CalendarProvider, WeekendNotFound
from app.schemas.weekend import SessionResultItem, SessionType, WeekendInfo

OPENF1_BASE_URL = "https://api.openf1.org/v1"

SESSION_NAMES = {
    "Practice 1": (SessionType.fp1, "FirstPractice"),
    "Practice 2": (SessionType.fp2, "SecondPractice"),
    "Practice 3": (SessionType.fp3, "ThirdPractice"),
    "Qualifying": (SessionType.qualifying, "Qualifying"),
    "Sprint Qualifying": (SessionType.sprint_qualifying, "SprintQualifying"),
    "Sprint Shootout": (SessionType.sprint_qualifying, "SprintQualifying"),
    "Sprint": (SessionType.sprint, "Sprint"),
    "Race": (SessionType.race, "Race"),
}

RELEVANT_MESSAGE = re.compile(r"PENALTY|DISQUALIF|\bRED FLAG|RACE SUSPENDED|RACE WILL NOT", re.IGNORECASE)


def format_duration(seconds: float) -> str:
    """83.956 -> 1:23.956 | 5256.635 -> 1:27:36.635"""
    ms = round(seconds * 1000)
    hours, ms = divmod(ms, 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    secs = f"{ms // 1000:02d}.{ms % 1000:03d}"
    return f"{hours}:{minutes:02d}:{secs}" if hours else f"{minutes}:{secs}"


def _last_value(value):
    """Na classificação os campos vêm como [Q1, Q2, Q3]; interessa o último preenchido."""
    if isinstance(value, list):
        return next((v for v in reversed(value) if v is not None), None)
    return value


class OpenF1Provider(CalendarProvider):
    def __init__(self, base_url: str = OPENF1_BASE_URL):
        self.base_url = base_url.rstrip("/")

    async def _get(self, path: str, params: dict) -> list[dict]:
        for wait in (1, 2, None):
            try:
                return await get_json(f"{self.base_url}/{path}", params)
            except httpx.HTTPStatusError as e:
                # 404 = sem dados; 401/403 = sessão ao vivo, restrita a assinantes
                if e.response.status_code in (401, 403, 404):
                    return []
                # 429 = limite de 3 requisições por segundo
                if e.response.status_code != 429 or wait is None:
                    raise
                await asyncio.sleep(wait)
        return []

    async def _season(self, year: str) -> list[tuple[dict, list[dict]]]:
        """[(meeting, sessões)] das etapas válidas, em ordem de rodada."""
        sessions = await self._get("sessions", {"year": year})
        by_meeting: dict[int, list[dict]] = {}
        for s in sessions:
            if not s.get("is_cancelled"):
                by_meeting.setdefault(s["meeting_key"], []).append(s)
        meetings = [
            m
            for m in await self._get("meetings", {"year": year})
            # testes de pré-temporada não têm corrida
            if not m.get("is_cancelled")
            and any(s["session_name"] == "Race" for s in by_meeting.get(m["meeting_key"], []))
        ]
        meetings.sort(key=lambda m: m["date_start"])
        return [(m, by_meeting[m["meeting_key"]]) for m in meetings]

    async def get_schedule(self, year: str) -> list[WeekendInfo]:
        out = []
        for round_, (meeting, meeting_sessions) in enumerate(await self._season(year), start=1):
            sessions = {
                SESSION_NAMES[s["session_name"]][1]: {
                    "date": s["date_start"][:10],
                    "time": s["date_start"][11:19] + "Z",
                }
                for s in meeting_sessions
                if s["session_name"] in SESSION_NAMES
            }
            race = sessions.pop("Race")
            out.append(
                WeekendInfo(
                    season=str(meeting["year"]),
                    round=str(round_),
                    race_name=meeting["meeting_name"],
                    circuit_name=meeting.get("circuit_short_name") or "",
                    locality=meeting.get("location") or "",
                    country=meeting.get("country_name") or "",
                    date=race["date"],
                    time=race["time"],
                    sessions=sessions,
                )
            )
        return out

    async def get_session_results(self, year: str, round: str, session: SessionType) -> list[SessionResultItem]:
        season = await self._season(year)
        if not round.isdigit() or not 1 <= int(round) <= len(season):
            raise WeekendNotFound(f"Corrida não encontrada na OpenF1: {year} rodada {round}")
        for s in season[int(round) - 1][1]:
            if SESSION_NAMES.get(s["session_name"], (None, None))[0] == session:
                key = {"session_key": s["session_key"]}
                results = await self._get("session_result", key)
                drivers = await self._get("drivers", key) if results else []
                return self._parse_results(results, drivers)
        return []

    @staticmethod
    def _parse_results(results: list[dict], drivers: list[dict]) -> list[SessionResultItem]:
        by_number = {d["driver_number"]: d for d in drivers}
        out = []
        for r in sorted(results, key=lambda r: r.get("position") or 999):
            driver = by_number.get(r["driver_number"], {})
            name = f"{driver.get('first_name') or ''} {driver.get('last_name') or ''}".strip()
            status = next((s.upper() for s in ("dsq", "dns", "dnf") if r.get(s)), None)
            duration, gap = _last_value(r.get("duration")), _last_value(r.get("gap_to_leader"))
            if r.get("points") is not None and r.get("position") != 1 and gap is not None:
                time = f"+{gap:.3f}" if isinstance(gap, (int, float)) else str(gap)
            else:
                time = format_duration(duration) if duration else None
            points = r.get("points")
            out.append(
                SessionResultItem(
                    position=str(r.get("position") or "-"),
                    driver=name or f"#{r['driver_number']}",
                    team=driver.get("team_name") or "",
                    time=time,
                    points=f"{points:g}" if points is not None else None,
                    status=status,
                )
            )
        return out

    async def get_track_events(self, start: datetime, limit: int = 15) -> list[str]:
        """Safety car, bandeira vermelha e punições da sessão iniciada em `start`."""
        sessions = await self._get("sessions", {"year": start.year})
        match = next(
            (
                s
                for s in sessions
                if abs(datetime.fromisoformat(s["date_start"]) - start) < timedelta(minutes=45)
            ),
            None,
        )
        if not match:
            return []
        return self._parse_events(await self._get("race_control", {"session_key": match["session_key"]}))[-limit:]

    @staticmethod
    def _parse_events(messages: list[dict]) -> list[str]:
        out = []
        for m in messages:
            text = m.get("message") or ""
            if m.get("category") == "SafetyCar" or m.get("flag") == "RED" or RELEVANT_MESSAGE.search(text):
                prefix = f"Volta {m['lap_number']}: " if m.get("lap_number") else ""
                out.append(prefix + text)
        return out
