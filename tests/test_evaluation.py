"""
Phase 5 Honest Evaluation Tests.
Verifies metrics.json, confusion_matrix.png, roc_curve.png, RESULTS.md, and
regenerated model_metadata.json exist, are evaluated strictly on test.csv (n=3000)
with no rule overrides, and match expected schema.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORTS_DIR = ROOT / "ml_pipeline" / "artifacts" / "reports"
META_PATH = ROOT / "ml_pipeline" / "artifacts" / "checkpoints" / "model_metadata.json"


def test_evaluation_artifacts_exist():
    for fname in ("metrics.json", "confusion_matrix.png", "roc_curve.png"):
        p = REPORTS_DIR / fname
        assert p.exists(), f"Missing report artifact: {p}"
        assert p.stat().st_size > 100
    assert (ROOT / "RESULTS.md").exists()
    assert META_PATH.exists()


def test_metrics_and_metadata_honesty():
    metrics = json.loads((REPORTS_DIR / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["split"] == "data/processed/test.csv"
    assert metrics["test_samples"] == 3000
    assert metrics["rule_override_applied"] is False
    assert metrics["threshold"] == 0.5

    for key in (
        "baseline_tfidf_lr",
        "trackphish_teacher_paper",
        "trackphish_teacher_enhanced",
        "trackphish_teacher_enhanced_with_guards",
    ):
        m = metrics["models"][key]
        assert m["total_samples"] == 3000
        cm = m["confusion_matrix"]
        assert cm["tn"] + cm["fp"] + cm["fn"] + cm["tp"] == 3000
        assert 0.0 <= m["accuracy"] <= 1.0
        assert 0.0 <= m["roc_auc"] <= 1.0

    assert metrics["with_guards_comparison_included"] is True
    assert metrics["models"]["trackphish_teacher_enhanced_with_guards"]["rule_override_applied"] is True

    meta = json.loads(META_PATH.read_text(encoding="utf-8"))
    assert meta["dataset"]["test_samples"] == 3000
    assert meta["enhanced_variant_test_metrics"] == metrics["models"]["trackphish_teacher_enhanced"]
    assert meta["enhanced_with_guards_test_metrics"] == metrics["models"]["trackphish_teacher_enhanced_with_guards"]
    assert meta["paper_variant_test_metrics"] == metrics["models"]["trackphish_teacher_paper"]
    if (REPORTS_DIR / "distillation_benchmark.json").exists():
        assert meta["student_metrics"] is not None
    else:
        assert meta["student_metrics"] is None
