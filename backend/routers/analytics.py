"""
Analytics & SOC Threat Metrics Router.
GET /api/v1/analytics: live scan summary counts, latency by mode, top attack vectors.
GET /api/v1/analytics/benchmarks: real evaluated metrics from metrics.json & distillation_benchmark.json
  with IEEE TIFS 2025 reported metrics separated clearly (Fixes BUG-7).
"""
import json
from fastapi import APIRouter, HTTPException
from ..schemas.url_scan import AnalyticsResponse
from ..core.db import get_db
from ml_pipeline.config import ARTIFACTS_DIR

router = APIRouter(prefix="/analytics", tags=["Threat Analytics"])

@router.get("", response_model=AnalyticsResponse, summary="Get summary threat intelligence metrics from MongoDB")
async def get_analytics_root():
    db = get_db()
    return db.get_analytics()

@router.get("/overview", response_model=AnalyticsResponse, summary="Get summary threat intelligence metrics (alias)")
async def get_overview():
    return await get_analytics_root()

@router.get("/benchmarks", summary="Get real held-out evaluation and Phase 7 latency benchmarks")
async def get_model_benchmarks():
    reports_dir = ARTIFACTS_DIR / "reports"
    metrics_path = reports_dir / "metrics.json"
    distill_path = reports_dir / "distillation_benchmark.json"
    standalone_path = reports_dir / "standalone_student_report.json"
    standalone_v2_path = reports_dir / "standalone_student_v2_report.json"
    ablations_path = reports_dir / "ablations.json"
    if not metrics_path.exists():
        raise HTTPException(
            status_code=404,
            detail="Evaluation report metrics.json not found. Run `python -m ml_pipeline.training.evaluate`.",
        )
    metrics_data = json.loads(metrics_path.read_text(encoding="utf-8"))
    distill_data = json.loads(distill_path.read_text(encoding="utf-8")) if distill_path.exists() else None
    standalone_data = json.loads(standalone_path.read_text(encoding="utf-8")) if standalone_path.exists() else None
    standalone_v2_data = json.loads(standalone_v2_path.read_text(encoding="utf-8")) if standalone_v2_path.exists() else None
    ablations_data = json.loads(ablations_path.read_text(encoding="utf-8")) if ablations_path.exists() else None
    return {
        "evaluation": metrics_data,
        "distillation_benchmark": distill_data,
        "standalone_student": standalone_data,
        "standalone_student_v2": standalone_v2_data,
        "ablations": ablations_data,
    }
