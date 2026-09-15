"""
PredictionService — stub para Random Forest.
O usuário treina o modelo (tópicos 2,3,4) e salva em models/rf_winner.joblib + features.json.
Este serviço apenas carrega e usa para /prediction/winner.
Se modelo não existe, retorna baseline heurístico (pole -> vencedor).
"""

import json
import pathlib
from typing import Any

import httpx

from app.repositories.history_provider import HistoryProvider
from app.schemas.weekend import SessionType

MODEL_PATH = pathlib.Path("models/rf_winner.joblib")
FEATURES_PATH = pathlib.Path("models/features.json")
MODEL_DIR = pathlib.Path("models")
MODEL_DIR.mkdir(parents=True, exist_ok=True)


def model_exists() -> bool:
    return MODEL_PATH.exists()


def load_model() -> Any | None:
    if not model_exists():
        return None
    try:
        import joblib  # type: ignore

        return joblib.load(MODEL_PATH)
    except Exception:
        return None


def load_features() -> list[str] | None:
    if FEATURES_PATH.exists():
        try:
            return json.loads(FEATURES_PATH.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


async def predict_winner(year: str, round: str, provider: str | None = None, top_k: int = 3) -> dict:
    """
    Se modelo RF existe: usa para predizer.
    Se não: baseline heurístico (grid quali) + nota.
    Retorna dict para PredictionResponse.
    """
    # tenta buscar grid quali
    from app.services.weekend_service import get_provider

    prov = get_provider(provider or "jolpica")
    try:
        weekend = await prov.get_weekend(year, round)
    except Exception:
        # fallback: next weekend
        weekend = await prov.get_next_weekend()
        year, round = weekend.season, weekend.round

    quali = await HistoryProvider().get_results(year, round, SessionType.qualifying)
    # se sem quali, tenta via weekend_service
    if not quali:
        try:
            quali_raw = await prov.get_session_results(year, round, SessionType.qualifying)  # type: ignore
            # converte SessionResultItem -> dict like HistoryProvider
            quali = [{"Driver": {"givenName": r.driver.split(" ")[0], "familyName": " ".join(r.driver.split(" ")[1:])}, "position": r.position, "Constructor": {"name": r.team}} for r in quali_raw]
        except Exception:
            quali = []

    # baseline: ordena por grid
    baseline_sorted = sorted(
        [
            {
                "driver": f"{q.get('Driver',{}).get('givenName','')} {q.get('Driver',{}).get('familyName','')}".strip() or q.get("driver",""),
                "team": q.get("Constructor",{}).get("name","") or q.get("team",""),
                "grid": int(q.get("position")) if str(q.get("position")).isdigit() else 99,
            }
            for q in quali
        ],
        key=lambda x: x["grid"],
    )

    # se modelo existe, tenta usar
    model = load_model()
    features = load_features()
    probabilities: list[dict] = []

    if model is not None and features is not None:
        try:
            import pandas as pd  # type: ignore

            # TODO: usuário implementa feature_builder real; aqui stub com grid apenas
            # O usuário substituirá este bloco após treino
            rows = []
            for b in baseline_sorted[:10]:
                rows.append({"grid_position": b["grid"]})
            df = pd.DataFrame(rows)
            # garante colunas
            for col in features:
                if col not in df.columns:
                    df[col] = 0
            df = df[features]
            proba = model.predict_proba(df)  # type: ignore
            # proba[:,1] se binário winner
            if proba.shape[1] == 2:
                scores = proba[:, 1]
            else:
                scores = proba.max(axis=1)
            for b, s in zip(baseline_sorted, scores):
                probabilities.append({"driver": b["driver"], "team": b["team"], "prob": round(float(s), 4)})
            probabilities = sorted(probabilities, key=lambda x: x["prob"], reverse=True)[:top_k]
            predicted = probabilities[0]["driver"] if probabilities else None
            return {
                "year": year,
                "round": round,
                "race_name": weekend.race_name,
                "predicted_winner": predicted,
                "probabilities": probabilities,
                "model_info": {"model": str(MODEL_PATH), "features": features, "type": "RandomForest (treinado pelo usuário)"},
                "note": None,
            }
        except Exception as e:
            # fallback para baseline se erro
            pass

    # baseline heurístico
    top = baseline_sorted[:top_k]
    # proba fictícia decrescente: 0.35, 0.22, 0.15 ...
    base_probs = [0.35, 0.22, 0.15, 0.09, 0.06, 0.04, 0.03, 0.02, 0.01, 0.01]
    for idx, b in enumerate(top):
        probabilities.append({"driver": b["driver"], "team": b["team"], "prob": base_probs[idx] if idx < len(base_probs) else 0.01})

    predicted = probabilities[0]["driver"] if probabilities else None
    note = "Modelo RF ainda não treinado (models/rf_winner.joblib não encontrado). Retornando baseline: pole position como favorito. Treine e salve o modelo para predição real (ver app/services/dataset_service.py)."
    if model_exists():
        note = f"Modelo encontrado mas falhou ao predizer, usando baseline. Verifique features em {FEATURES_PATH}."

    return {
        "year": year,
        "round": round,
        "race_name": weekend.race_name,
        "predicted_winner": predicted,
        "probabilities": probabilities,
        "model_info": {"model": str(MODEL_PATH) + (" (existe)" if model_exists() else " (não encontrado)"), "type": "baseline-grid-heuristic", "expected_features": load_features() or []},
        "note": note,
    }
