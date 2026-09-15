"""
HistoryProvider — coleta histórica Jolpica para dataset RF.

Baixa e cacheia:
  - {year}/{round}.json (info corrida)
  - {year}/{round}/results.json
  - {year}/{round}/qualifying.json
  - {year}/{round}/sprint.json, practice/1,2,3.json (se existir)
  - driver standings opcional

Cache em data/raw/{year}_{round}_{endpoint}.json
"""

import json
import pathlib
from datetime import datetime

import httpx

from app.schemas.weekend import SessionType

JOLPICA_BASE = "https://api.jolpi.ca/ergast/f1"
TIMEOUT = 15.0
CACHE_DIR = pathlib.Path("data/raw")
CACHE_DIR.mkdir(parents=True, exist_ok=True)


class HistoryProvider:
    def __init__(self, base_url: str = JOLPICA_BASE, use_cache: bool = True):
        self.base_url = base_url.rstrip("/")
        self.use_cache = use_cache

    def _cache_path(self, year: str, round_: str, endpoint: str) -> pathlib.Path:
        safe = endpoint.replace("/", "_").replace(".json", "")
        return CACHE_DIR / f"{year}_{round_}_{safe}.json"

    async def _get(self, path: str, year: str, round_: str) -> dict | list | None:
        cache = self._cache_path(year, round_, path)
        if self.use_cache and cache.exists():
            try:
                return json.loads(cache.read_text(encoding="utf-8"))
            except Exception:
                pass
        url = f"{self.base_url}/{path.lstrip('/')}"
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
                resp = await client.get(url, headers={"Accept": "application/json"})
                if resp.status_code == 404:
                    return None
                resp.raise_for_status()
                data = resp.json()
                # salva cache
                try:
                    cache.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                except Exception:
                    pass
                return data
        except Exception:
            return None

    async def get_race_info(self, year: str, round_: str) -> dict | None:
        data = await self._get(f"{year}/{round_}.json", year, round_)
        if not data:
            return None
        races = data.get("MRData", {}).get("RaceTable", {}).get("Races", [])
        return races[0] if races else None

    async def get_results(self, year: str, round_: str, session: SessionType) -> list[dict]:
        endpoint_map = {
            SessionType.race: f"{year}/{round_}/results.json",
            SessionType.qualifying: f"{year}/{round_}/qualifying.json",
            SessionType.sprint: f"{year}/{round_}/sprint.json",
            SessionType.fp1: f"{year}/{round_}/practice/1.json",
            SessionType.fp2: f"{year}/{round_}/practice/2.json",
            SessionType.fp3: f"{year}/{round_}/practice/3.json",
        }
        path = endpoint_map.get(session)
        if not path:
            return []
        data = await self._get(path, year, round_)
        if not data:
            return []
        races = data.get("MRData", {}).get("RaceTable", {}).get("Races", [])
        if not races:
            return []
        race = races[0]
        # normaliza por tipo
        if session == SessionType.qualifying:
            return race.get("QualifyingResults", [])
        # race/sprint keys variam
        key = "Results" if session == SessionType.race else "SprintResults"
        return race.get(key) or race.get("Results") or race.get("SprintResults") or race.get("PracticeResults") or []

    async def get_schedule_year(self, year: str) -> list[dict]:
        data = await self._get(f"{year}.json", year, "schedule")
        if not data:
            return []
        return data.get("MRData", {}).get("RaceTable", {}).get("Races", [])

    async def collect_season(self, year: str) -> list[dict]:
        """Coleta todas as corridas do ano com results+quali para dataset."""
        schedule = await self.get_schedule_year(year)
        season_data = []
        for race in schedule:
            rnd = race.get("round")
            # só coleta corridas já ocorridas (date <= hoje)
            try:
                race_date = datetime.strptime(race.get("date",""), "%Y-%m-%d").date()
                if race_date > datetime.utcnow().date():
                    continue
            except Exception:
                pass
            results = await self.get_results(year, rnd, SessionType.race)
            quali = await self.get_results(year, rnd, SessionType.qualifying)
            season_data.append({
                "year": year,
                "round": rnd,
                "race": race,
                "results": results,
                "qualifying": quali,
            })
        return season_data
