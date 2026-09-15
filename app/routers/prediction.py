from fastapi import APIRouter, Query

from app.schemas.prediction import DatasetInfo, PredictionRequest, PredictionResponse
from app.services.prediction_service import predict_winner, model_exists

router = APIRouter(prefix="/prediction", tags=["Prediction - Random Forest"])


@router.post("/winner", summary="Prediz vencedor da corrida (Random Forest)", response_model=PredictionResponse)
async def winner(req: PredictionRequest):
    """
    Prediz vencedor. Se `models/rf_winner.joblib` existe (treinado pelo usuário), usa RF.
    Caso contrário, retorna baseline heurístico (pole).
    """
    result = await predict_winner(req.year, req.round, req.provider, req.top_k)
    return PredictionResponse(**result)


@router.get("/winner", summary="Prediz vencedor via GET")
async def winner_get(
    year: str = Query(..., description="Ano, ex: 2026"),
    round: str = Query(..., description="Rodada, ex: 14"),
    provider: str | None = Query("jolpica", description="Provider: jolpica|motorsport"),
    top_k: int = Query(3, ge=1, le=10),
):
    result = await predict_winner(year, round, provider, top_k)
    return PredictionResponse(**result)


@router.post("/build-dataset", summary="Gera dataset CSV/JSON (para treino)")
async def build_dataset(
    years: str = Query("2023,2024,2025", description="Anos separados por vírgula, ex: 2023,2024,2025"),
    use_cache: bool = Query(True, description="Usa cache data/raw se existir"),
):
    """
    Gera dataset para o usuário treinar (tópicos 2-4). Salva em `data/processed/dataset.csv`.
    O usuário faz feature engineering + treino + validação.
    """
    from app.services.dataset_service import COLUMNS, build_dataset as _build

    years_list = [y.strip() for y in years.split(",") if y.strip()]
    rows, csv_path, json_path = await _build(years_list, use_cache=use_cache)

    # preview 3 linhas
    preview = rows[:3]
    return DatasetInfo(
        years=years_list,
        total_races=len({(r["year"], r["round"]) for r in rows}),
        total_rows=len(rows),
        columns=COLUMNS,
        preview=preview,
        files={"csv": str(csv_path), "json": str(json_path)},
    )


@router.get("/dataset-info", summary="Info do dataset gerado")
async def dataset_info():
    import pathlib, json, csv

    csv_path = pathlib.Path("data/processed/dataset.csv")
    json_path = pathlib.Path("data/processed/dataset.json")
    if not csv_path.exists():
        return {"exists": False, "msg": "Dataset ainda não gerado. POST /prediction/build-dataset?years=2023,2024,2025"}
    rows = []
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader):
            if i < 3:
                rows.append(row)
            if i >= 10000:
                break
        total = sum(1 for _ in open(csv_path, encoding="utf-8")) - 1
    cols = reader.fieldnames or []
    return {
        "exists": True,
        "files": {"csv": str(csv_path), "json": str(json_path) if json_path.exists() else None},
        "columns": cols,
        "total_rows": total,
        "preview": rows,
        "model_exists": model_exists(),
        "note": "Você (usuário) faz tópicos 2,3,4: feature engineering avançado + split/label + RF train/validation. Salve o modelo em models/rf_winner.joblib e features em models/features.json",
    }


@router.get("/model-status", summary="Status do modelo RF")
async def model_status():
    import pathlib

    exists = model_exists()
    feats = None
    if pathlib.Path("models/features.json").exists():
        try:
            import json

            feats = json.loads(pathlib.Path("models/features.json").read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "model_exists": exists,
        "model_path": "models/rf_winner.joblib",
        "features_path": "models/features.json",
        "features": feats,
        "instructions": "Treine localmente: use data/processed/dataset.csv, faça feature engineering, treine RandomForest, salve com joblib.dump(model, 'models/rf_winner.joblib') e json.dump(list(X.columns), open('models/features.json','w'))",
    }
