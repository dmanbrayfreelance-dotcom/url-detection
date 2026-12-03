"""
Phase 7 Verification Tests: Knowledge Distillation, ONNX Export, INT8 Quantization,
100-URL Output Parity (< 1e-3), Benchmarks, and Strict Backend INT8 Requirement.
"""
import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import onnx
import torch
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from ml_pipeline.config import ARTIFACTS_DIR, CHECKPOINTS_DIR, ONNX_DIR
from ml_pipeline.embeddings.static_embeddings import StaticEmbeddingExtractor
from ml_pipeline.embeddings.transformer_embeddings import ContextualTransformerExtractor
from ml_pipeline.models.student_distiller import (
    DistillationManager,
    load_student_checkpoint,
)
from ml_pipeline.preprocessing.free_host_analyzer import FreeHostAnalyzer
from ml_pipeline.preprocessing.homoglyph_guard import HomoglyphGuard
from ml_pipeline.preprocessing.lexical_entropy import LexicalEntropyAnalyzer
from ml_pipeline.preprocessing.url_sanitizer import URLSanitizer
from ml_pipeline.training.train import TrackPhishDataset

REPORTS_DIR = ARTIFACTS_DIR / "reports"


def test_student_checkpoints_and_onnx_artifacts_exist():
    student_pt = CHECKPOINTS_DIR / "trackphish_student.pt"
    fp32_onnx = ONNX_DIR / "trackphish_student.onnx"
    int8_onnx = ONNX_DIR / "trackphish_student_int8.onnx"
    bench_json = REPORTS_DIR / "distillation_benchmark.json"

    for p in (student_pt, fp32_onnx, int8_onnx, bench_json):
        assert p.exists(), f"Missing Phase 7 artifact: {p}"

    # Must be real ONNX graphs (far larger than legacy 26-byte placeholder)
    assert fp32_onnx.stat().st_size > 50_000
    assert int8_onnx.stat().st_size > 20_000
    assert int8_onnx.stat().st_size < fp32_onnx.stat().st_size

    onnx.checker.check_model(str(fp32_onnx))
    onnx.checker.check_model(str(int8_onnx))


def test_onnx_runtime_matches_pytorch_within_1e3_on_100_urls():
    student = load_student_checkpoint(CHECKPOINTS_DIR / "trackphish_student.pt", device="cpu")
    mgr_fp32 = DistillationManager(onnx_dir=ONNX_DIR, prefer_int8=False, require_int8=False)
    mgr_int8 = DistillationManager(onnx_dir=ONNX_DIR, prefer_int8=True, require_int8=True)

    static_ext = StaticEmbeddingExtractor()
    trans_ext = ContextualTransformerExtractor(device="cpu")
    test_ds = TrackPhishDataset("test", static_ext, trans_ext)

    xs, auxs = [], []
    for i in range(100):
        x, aux, _ = test_ds[i]
        xs.append(x.numpy())
        auxs.append(aux.numpy())
    x_np = np.stack(xs, axis=0).astype(np.float32)
    aux_np = np.stack(auxs, axis=0).astype(np.float32)

    student.eval()
    with torch.no_grad():
        pt_logits = student(torch.from_numpy(x_np), torch.from_numpy(aux_np)).numpy().reshape(-1)
    pt_probs = 1.0 / (1.0 + np.exp(-np.clip(pt_logits, -60.0, 60.0)))

    fp32_logits, _ = mgr_fp32.predict_batch(x_np, aux_np)
    fp32_logits = fp32_logits.reshape(-1)
    fp32_probs = 1.0 / (1.0 + np.exp(-np.clip(fp32_logits, -60.0, 60.0)))

    assert float(np.max(np.abs(pt_logits - fp32_logits))) < 1e-3
    assert float(np.max(np.abs(pt_probs - fp32_probs))) < 1e-3

    # INT8 model must also run cleanly and remain finite with close mean probability alignment
    int8_logits, _ = mgr_int8.predict_batch(x_np, aux_np)
    int8_probs = 1.0 / (1.0 + np.exp(-np.clip(int8_logits.reshape(-1), -60.0, 60.0)))
    assert np.isfinite(int8_probs).all()
    assert float(np.mean(np.abs(pt_probs - int8_probs))) < 0.05


def test_backend_onnx_student_requires_real_int8_and_fails_loudly_when_missing(tmp_path, monkeypatch):
    # Even if FP32 model exists in tmp_path, require_int8=True must refuse fallback and raise FileNotFoundError
    fp32_src = ONNX_DIR / "trackphish_student.onnx"
    if fp32_src.exists():
        shutil.copy2(fp32_src, tmp_path / "trackphish_student.onnx")

    strict_mgr = DistillationManager(onnx_dir=tmp_path, prefer_int8=True, require_int8=True)
    try:
        strict_mgr.ensure_ready()
        assert False, "Expected FileNotFoundError when trackphish_student_int8.onnx is missing"
    except FileNotFoundError as exc:
        assert "trackphish_student_int8.onnx" in str(exc)

    # Verify backend /api/v1/scan in onnx_student mode fails with HTTP 503 if INT8 is missing
    from backend.main import app
    from backend.services.inference_service import inference_service

    assert inference_service.distillation_manager.require_int8 is True
    assert inference_service.distillation_manager.prefer_int8 is True

    monkeypatch.setattr(inference_service, "distillation_manager", strict_mgr)
    client = TestClient(app)
    resp_err = client.post("/api/v1/scan", json={"url": "https://example.com", "inference_mode": "onnx_student"})
    assert resp_err.status_code == 503
    assert "trackphish_student_int8.onnx" in resp_err.json()["detail"]

    # Now restore real INT8 manager + lightweight explainability stub and verify onnx_student runs real INT8 ONNX
    real_int8_mgr = DistillationManager(onnx_dir=ONNX_DIR, prefer_int8=True, require_int8=True)
    assert real_int8_mgr.ensure_ready().name == "trackphish_student_int8.onnx"
    monkeypatch.setattr(inference_service, "distillation_manager", real_int8_mgr)

    from ml_pipeline.training.explainability import TokenExplainabilityEngine

    stub_engine = object.__new__(TokenExplainabilityEngine)
    stub_engine.sanitizer = URLSanitizer()
    stub_engine.homoglyph_guard = HomoglyphGuard()
    stub_engine.free_host_analyzer = FreeHostAnalyzer(enable_short_url_expansion=False)
    stub_engine.lexical_analyzer = LexicalEntropyAnalyzer()
    stub_engine.static_embedder = SimpleNamespace(
        extract_static_sequence=lambda toks: np.zeros((128, 300), dtype=np.float32)
    )
    stub_engine.trans_embedder = SimpleNamespace(
        extract_contextual_sequence=lambda toks, raw_url=None: np.zeros((128, 128), dtype=np.float32)
    )
    stub_engine._teacher_model = SimpleNamespace(
        predict_url=lambda emb, aux: (0.25, np.full((128,), 0.01, dtype=np.float32))
    )
    monkeypatch.setattr(inference_service, "explainability_engine", stub_engine)

    resp_ok = client.post("/api/v1/scan", json={"url": "https://example.com", "inference_mode": "onnx_student"})
    assert resp_ok.status_code == 200
    body = resp_ok.json()
    assert body["model_mode"] == "onnx_student"
    assert 0.0 <= body["phishing_probability"] <= 1.0


def test_distillation_benchmark_and_metadata_populated():
    bench = json.loads((REPORTS_DIR / "distillation_benchmark.json").read_text(encoding="utf-8"))
    assert bench["parity_check_100_urls"]["num_urls_checked"] == 100
    assert bench["parity_check_100_urls"]["fp32_within_1e3"] is True

    for key in ("teacher_pytorch", "student_pytorch", "student_onnx_fp32", "student_onnx_int8"):
        v = bench["variants"][key]
        assert v["size_mb"] > 0
        assert v["model_only_latency"]["bench_runs"] == 200
        assert v["model_only_latency"]["avg_ms"] > 0
        assert v["model_only_latency"]["p95_ms"] >= v["model_only_latency"]["avg_ms"]
        assert v["end_to_end_latency"]["avg_ms"] > v["model_only_latency"]["avg_ms"]
        assert v["test_metrics"]["total_samples"] == 3000

    meta = json.loads((CHECKPOINTS_DIR / "model_metadata.json").read_text(encoding="utf-8"))
    assert meta["student_metrics"] is not None
    assert "student_onnx_int8" in meta["student_metrics"]
