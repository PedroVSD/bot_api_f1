"""
DatasetService — gera dataset CSV/JSON para o usuário treinar Random Forest.

O usuário é responsável por:
  - tópico 2: feature engineering avançado
  - tópico 3: split / label refinado
  - tópico 4: treino/validação RF

Este serviço apenas:
  - coleta histórico Jolpica (via HistoryProvider)
  - monta linhas por piloto/corrida com features básicas já disponíveis
  - salva em data/processed/dataset.csv e dataset.json
  - expõe via API para preview

Features básicas (14 cols) — o usuário expande no notebook:
  year, round, race_name, circuit, driver, team, grid_position, qualifying_time,
  championship_points_before, championship_position_before, avg_finish_last5,
  wins_season, podiums_season, result_position, is_winner, date

Uso:
  uv run python -m app.services.dataset_service --years 2023,2024,2025 --out data/processed/dataset.csv
  ou via API POST /prediction/build-dataset
"""

import csv
import json
import pathlib
import asyncio
from collections import defaultdict

from app.repositories.history_provider import HistoryProvider

PROCESSED_DIR = pathlib.Path("data/processed")
PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

COLUMNS = [
    "year",
    "round",
    "race_name",
    "circuit",
    "driver",
    "team",
    "grid_position",
    "qualifying_time",
    "championship_points_before",
    "championship_position_before",
    "avg_finish_last5",
    "wins_season",
    "podiums_season",
    "result_position",
    "is_winner",
    "date",
]


def _parse_time_to_seconds(t: str | None) -> float | None:
    if not t or ":" not in t:
        return None
    try:
        parts = t.split(":")
        if len(parts) == 2:
            m, s = parts
            return float(m) * 60 + float(s)
        elif len(parts) == 3:
            h, m, s = parts
            return float(h) * 3600 + float(m) * 60 + float(s)
    except Exception:
        return None
    return None


async def build_dataset(years: list[str], use_cache: bool = True) -> tuple[list[dict], pathlib.Path, pathlib.Path]:
    provider = HistoryProvider(use_cache=use_cache)
    rows: list[dict] = []

    # estado por temporada: pontos e histórico por piloto
    for year in years:
        print(f"[dataset] coletando {year}...")
        season_data = await provider.collect_season(year)
        print(f"[dataset] {year}: {len(season_data)} corridas com dados")

        # acumula standings ao longo da temporada
        points_table: dict[str, int] = defaultdict(int)
        wins_table: dict[str, int] = defaultdict(int)
        podiums_table: dict[str, int] = defaultdict(int)
        finishes_table: dict[str, list[int]] = defaultdict(list)

        for entry in season_data:
            race = entry["race"]
            rnd = entry["round"]
            results = entry["results"]
            quali = entry["qualifying"]
            race_name = race.get("raceName", "")
            circuit = race.get("Circuit", {}).get("circuitName", "")
            date = race.get("date", "")

            # mapa quali pos por piloto
            quali_map: dict[str, dict] = {}
            for q in quali:
                driver = f"{q.get('Driver',{}).get('givenName','')} {q.get('Driver',{}).get('familyName','')}".strip()
                pos = q.get("position")
                qtime = q.get("Q3") or q.get("Q2") or q.get("Q1")
                quali_map[driver] = {"position": int(pos) if str(pos).isdigit() else None, "time": qtime}

            # ordena standings antes da corrida (para features before)
            sorted_before = sorted(points_table.items(), key=lambda x: x[1], reverse=True)
            pos_before_map = {driver: idx+1 for idx, (driver, _) in enumerate(sorted_before)}

            for res in results:
                driver = f"{res.get('Driver',{}).get('givenName','')} {res.get('Driver',{}).get('familyName','')}".strip()
                team = res.get("Constructor", {}).get("name", "")
                pos_str = res.get("position", "")
                try:
                    pos_int = int(pos_str)
                except Exception:
                    pos_int = None
                is_winner = 1 if pos_str == "1" else 0

                qinfo = quali_map.get(driver, {})
                grid = qinfo.get("position")
                qtime = qinfo.get("time")

                # avg finish last5
                finishes = finishes_table.get(driver, [])
                avg5 = sum(finishes[-5:]) / len(finishes[-5:]) if finishes else None

                row = {
                    "year": year,
                    "round": rnd,
                    "race_name": race_name,
                    "circuit": circuit,
                    "driver": driver,
                    "team": team,
                    "grid_position": grid,
                    "qualifying_time": qtime,
                    "championship_points_before": points_table.get(driver),
                    "championship_position_before": pos_before_map.get(driver),
                    "avg_finish_last5": round(avg5, 2) if avg5 is not None else None,
                    "wins_season": wins_table.get(driver, 0),
                    "podiums_season": podiums_table.get(driver, 0),
                    "result_position": pos_int,
                    "is_winner": is_winner,
                    "date": date,
                }
                rows.append(row)

            # atualiza acumulados após corrida
            for res in results:
                driver = f"{res.get('Driver',{}).get('givenName','')} {res.get('Driver',{}).get('familyName','')}".strip()
                pts = res.get("points", "0")
                try:
                    pts_int = int(float(pts))
                except Exception:
                    pts_int = 0
                points_table[driver] += pts_int
                pos_str = res.get("position", "")
                try:
                    p = int(pos_str)
                    finishes_table[driver].append(p)
                    if p == 1:
                        wins_table[driver] += 1
                    if p <= 3:
                        podiums_table[driver] += 1
                except Exception:
                    pass

    # salva
    csv_path = PROCESSED_DIR / "dataset.csv"
    json_path = PROCESSED_DIR / "dataset.json"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in COLUMNS})

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)

    print(f"[dataset] salvo: {csv_path} ({len(rows)} linhas) e {json_path}")
    return rows, csv_path, json_path


def build_dataset_sync(years: list[str]) -> tuple[list[dict], pathlib.Path, pathlib.Path]:
    return asyncio.run(build_dataset(years))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Gera dataset para RF")
    parser.add_argument("--years", default="2023,2024,2025", help="anos separados por vírgula")
    parser.add_argument("--out", default=None, help="path csv out (opcional)")
    args = parser.parse_args()
    years = [y.strip() for y in args.years.split(",") if y.strip()]
    rows, csv_path, json_path = build_dataset_sync(years)
    if args.out and args.out != str(csv_path):
        import shutil
        shutil.copy(csv_path, args.out)
        print(f"copiado para {args.out}")
    print(f"Colunas: {COLUMNS}")
    print(f"Preview 3 linhas: {rows[:3]}")
