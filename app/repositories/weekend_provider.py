"""
Calendário e resultados do fim de semana de corrida.

`CalendarProvider` é a base das fontes de DADOS (Jolpica, ESPN, OpenF1).
Regra: `get_session_results` devolve somente o resultado real da sessão pedida,
ou lista vazia. Notícias e classificação do campeonato têm métodos próprios.
"""

import asyncio
from datetime import datetime, timedelta, timezone

import httpx

from app.core.http import get_json
from app.core.timezone import format_session_time, get_local_tz, utc_to_local
from app.schemas.weekend import (
    SESSION_KEY_LABELS,
    SESSION_LABELS,
    SessionResultItem,
    SessionType,
    StandingItem,
    WeekendInfo,
)

RACE_DURATION = timedelta(hours=3)
CURRENT_WEEKEND_GRACE = timedelta(days=3)


class WeekendNotFound(LookupError):
    """Nenhuma corrida corresponde ao pedido."""


def race_start(weekend: WeekendInfo) -> datetime | None:
    """Início da corrida em UTC (None se a fonte não tiver a data)."""
    try:
        time = (weekend.time or "00:00:00").replace("Z", "")
        return datetime.fromisoformat(f"{weekend.date}T{time}").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def pick_next(schedule: list[WeekendInfo], now: datetime) -> WeekendInfo | None:
    """Primeira corrida que ainda não terminou."""
    upcoming = [(s, w) for w in schedule if (s := race_start(w)) and s + RACE_DURATION > now]
    return min(upcoming, key=lambda x: x[0])[1] if upcoming else None


def pick_recent(schedule: list[WeekendInfo], now: datetime) -> WeekendInfo | None:
    """Corrida disputada nos últimos dias, cujo fim de semana ainda é notícia."""
    recent = [(s, w) for w in schedule if (s := race_start(w)) and s <= now <= s + CURRENT_WEEKEND_GRACE]
    return max(recent, key=lambda x: x[0])[1] if recent else None


class CalendarProvider:
    async def get_schedule(self, year: str) -> list[WeekendInfo]:
        raise NotImplementedError

    async def get_session_results(self, year: str, round: str, session: SessionType) -> list[SessionResultItem]:
        raise NotImplementedError

    async def get_current_schedule(self) -> list[WeekendInfo]:
        return await self.get_schedule(str(datetime.now(timezone.utc).year))

    async def get_next_weekend(self) -> WeekendInfo:
        """Próxima corrida; depois da última etapa, procura na temporada seguinte."""
        now = datetime.now(timezone.utc)
        for year in (now.year, now.year + 1):
            weekend = pick_next(await self.get_schedule(str(year)), now)
            if weekend:
                return weekend
        raise WeekendNotFound("Nenhuma próxima corrida no calendário")

    async def get_current_weekend(self) -> WeekendInfo:
        """Corrida recém-disputada (até 3 dias) ou, se não houver, a próxima."""
        recent = pick_recent(await self.get_current_schedule(), datetime.now(timezone.utc))
        return recent or await self.get_next_weekend()

    async def get_weekend(self, year: str, round: str) -> WeekendInfo:
        if round == "next":
            return await self.get_next_weekend()
        for weekend in await self.get_schedule(year):
            if weekend.round == round:
                return weekend
        raise WeekendNotFound(f"Corrida não encontrada: {year} rodada {round}")


class JolpicaProvider(CalendarProvider):
    """Jolpica F1 API (sucessora do Ergast). Não publica treinos nem classificação da sprint."""

    def __init__(self, base_url: str = "https://api.jolpi.ca/ergast/f1"):
        self.base_url = base_url.rstrip("/")

    async def _get(self, path: str) -> dict:
        data = await get_json(f"{self.base_url}/{path}")
        return data["MRData"]

    def _parse_weekend(self, race: dict) -> WeekendInfo:
        circuit = race.get("Circuit", {})
        location = circuit.get("Location", {})
        return WeekendInfo(
            season=race.get("season", ""),
            round=race.get("round", ""),
            race_name=race.get("raceName", ""),
            circuit_name=circuit.get("circuitName", ""),
            locality=location.get("locality", ""),
            country=location.get("country", ""),
            date=race.get("date", ""),
            time=race.get("time"),
            sessions={key: race[key] for key in SESSION_KEY_LABELS if race.get(key)},
        )

    async def get_schedule(self, year: str) -> list[WeekendInfo]:
        data = await self._get(f"{year}.json")
        return [self._parse_weekend(r) for r in data["RaceTable"]["Races"]]

    async def get_session_results(self, year: str, round: str, session: SessionType) -> list[SessionResultItem]:
        endpoints = {
            SessionType.race: ("results", "Results"),
            SessionType.qualifying: ("qualifying", "QualifyingResults"),
            SessionType.sprint: ("sprint", "SprintResults"),
        }
        if session not in endpoints:
            return []
        endpoint, key = endpoints[session]
        try:
            data = await self._get(f"{year}/{round}/{endpoint}.json")
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return []
            raise
        races = data["RaceTable"]["Races"]
        return [self._parse_result(r) for r in races[0].get(key, [])] if races else []

    @staticmethod
    def _parse_result(r: dict) -> SessionResultItem:
        return SessionResultItem(
            position=r.get("position", ""),
            driver=f"{r['Driver']['givenName']} {r['Driver']['familyName']}",
            team=r.get("Constructor", {}).get("name", ""),
            time=(r.get("Time") or {}).get("time") or r.get("Q3") or r.get("Q2") or r.get("Q1"),
            points=r.get("points"),
            status=r.get("status"),
        )

    async def get_standings(self) -> list[StandingItem]:
        data, last = await asyncio.gather(
            self._get("current/driverstandings.json"), self._get("current/last/results.json")
        )
        lists = data["StandingsTable"]["StandingsLists"]
        if not lists:
            return []
        # quem trocou de equipe no ano aparece com todas, sem ordem confiável:
        # vale a da última corrida
        last_team = {
            r["Driver"]["driverId"]: r["Constructor"]["name"]
            for race in last["RaceTable"]["Races"]
            for r in race["Results"]
        }
        return [
            StandingItem(
                position=s.get("position") or s.get("positionText", ""),
                driver=f"{s['Driver']['givenName']} {s['Driver']['familyName']}",
                team=last_team.get(s["Driver"]["driverId"])
                or " / ".join(c["name"] for c in s.get("Constructors", [])),
                points=s["points"],
                wins=s.get("wins"),
                number=s["Driver"].get("permanentNumber"),
                nationality=s["Driver"].get("nationality"),
                season=lists[0]["season"],
            )
            for s in lists[0]["DriverStandings"]
        ]


def format_sessions(weekend: WeekendInfo) -> list[str]:
    """Linhas 'Treino Livre 1: 2026-09-04 08:30:00 -03' em horário local."""
    return [
        f"{label}: {format_session_time(weekend.sessions[key])}"
        for key, label in SESSION_KEY_LABELS.items()
        if weekend.sessions.get(key)
    ]


def build_raw_message(weekend: WeekendInfo, session: SessionType, results: list[SessionResultItem]) -> str:
    """Mensagem factual (horário local) que alimenta a LLM."""
    date_local, time_local = utc_to_local(weekend.date, weekend.time)
    label = SESSION_LABELS[session]
    lines = [
        f"🏁 {weekend.race_name} - {label}",
        f"📍 {weekend.circuit_name} ({weekend.locality}, {weekend.country})",
        f"📅 Corrida: {date_local} {time_local or ''} ({get_local_tz()}) | Temporada {weekend.season} - Rodada {weekend.round}",
        "",
    ]
    if not results:
        lines.append("Resultados ainda não disponíveis. Horários do fim de semana (horário local):")
        lines += [f" - {line}" for line in format_sessions(weekend)]
        return "\n".join(lines)

    lines.append(f"Resultados - {label}:")
    for r in results[:10]:
        extra = f" ({r.team})" if r.team else ""
        extra += f" | {r.time}" if r.time else ""
        if r.points and r.points != "0":
            extra += f" | {r.points} pts"
        if r.status and r.status != "Finished":
            extra += f" | {r.status}"
        lines.append(f"{r.position}. {r.driver}{extra}")
    if len(results) > 10:
        lines.append(f"... e mais {len(results) - 10} pilotos")
    return "\n".join(lines)
