"""
Phase 8 End-to-End API, Privacy, Validation, Extension & Dashboard Integrity Tests (Tasks 8.1-8.9).
Tests FastAPI TestClient across /health, /scan, /batch, /feedback, /logs, /analytics,
/analytics/benchmarks, invalid inputs (400), query-string PII redaction, startup model loading,
attention vs rule overlay separation, and Chrome extension manifest/popup hygiene.
"""
import csv
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.core.db import redact_url_for_storage
from backend.main import app
from backend.services.inference_service import inference_service


def test_redact_url_for_storage():
    clean, changed = redact_url_for_storage("https://www.google.com/search?q=phishing_secret&token=abc123")
    assert changed is True
    assert "phishing_secret" not in clean
    assert "abc123" not in clean
    assert "q=sha256_" in clean
    assert "token=sha256_" in clean

    plain, unchanged = redact_url_for_storage("https://www.google.com/about")
    assert unchanged is False
    assert plain == "https://www.google.com/about"


def test_startup_warmup_health_and_benchmarks_endpoint():
    with TestClient(app) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "healthy"
        assert "using_in_memory_fallback" in body["database"]
        assert body["models"]["models_warmed_up"] is True
        assert body["models"]["teacher_loaded"] is True
        assert body["models"]["student_int8_loaded"] is True
        assert body["models"]["student_onnx_file"] == "trackphish_student_int8.onnx"

        bench_resp = client.get("/api/v1/analytics/benchmarks")
        assert bench_resp.status_code == 200
        b_json = bench_resp.json()
        assert b_json["evaluation"]["test_samples"] == 3000
        assert "trackphish_teacher_enhanced" in b_json["evaluation"]["models"]
        assert "ieee_paper_reported" in b_json["evaluation"]
        assert b_json["distillation_benchmark"]["variants"]["student_onnx_int8"]["size_mb"] > 0


def test_invalid_url_inputs_return_400():
    with TestClient(app) as client:
        # Empty / whitespace URL
        r1 = client.post("/api/v1/scan", json={"url": "   "})
        assert r1.status_code == 400

        # Exceeding 2048 chars
        r2 = client.post("/api/v1/scan", json={"url": "https://example.com/" + ("a" * 2050)})
        assert r2.status_code == 400

        # Disallowed non-http/https schemes
        for bad_scheme in ("javascript:alert(1)", "ftp://files.example.com/a", "file:///etc/passwd"):
            r3 = client.post("/api/v1/scan", json={"url": bad_scheme})
            assert r3.status_code == 400, f"Expected 400 for {bad_scheme}, got {r3.status_code}"

        # Embedded whitespace inside URL
        r4 = client.post("/api/v1/scan", json={"url": "https://example.com/bad url"})
        assert r4.status_code == 400

        # Invalid inference mode
        r5 = client.post("/api/v1/scan", json={"url": "https://example.com", "inference_mode": "unknown_mode"})
        assert r5.status_code == 400

        # Batch rejects invalid URL with 400
        r6 = client.post("/api/v1/batch", json={"urls": ["https://example.com", "javascript:evil()"], "inference_mode": "onnx_student"})
        assert r6.status_code == 400

        # Feedback rejects invalid URL / verdict with 400
        r7 = client.post("/api/v1/feedback", json={"url": "ftp://bad.org", "corrected_verdict": "phishing"})
        assert r7.status_code == 400


def test_end_to_end_real_scan_logs_redaction_and_heatmap_separation():
    # Pick a real labeled phishing URL from test.csv without ever visiting it in a browser
    test_csv = ROOT_DIR / "data" / "processed" / "test.csv"
    with open(test_csv, "r", encoding="utf-8") as f:
        phish_url = next(r["url"] for r in csv.DictReader(f) if r["label"] == "1")

    with TestClient(app) as client:
        # 1. Scan benign https://www.google.com with secret query param using Teacher Attention mode
        secret_google = "https://www.google.com/search?auth_secret=superSensitiveToken999"
        r_good = client.post("/api/v1/scan", json={"url": secret_google, "inference_mode": "teacher_attention"})
        assert r_good.status_code == 200
        good_data = r_good.json()
        assert good_data["is_phishing"] is False
        assert good_data["model_version"] == "2.0.0"
        assert good_data["verdict_source"] in ("model", "guard_override")
        assert good_data["model_latency_ms"] >= 0.0
        assert good_data["latency_ms"] >= good_data["model_latency_ms"]
        assert len(good_data["tokens"]) > 0
        # Verify trained min-max normalized attention weights are valid [0, 1] and aligned (delimiters = 0.0)
        assert all(0.0 <= t["weight"] <= 1.0 for t in good_data["tokens"])
        assert all(t["weight"] == 0.0 for t in good_data["tokens"] if t["category"] == "delimiter")
        assert max(t["weight"] for t in good_data["tokens"]) > 0.0

        # 2. Scan real phishing URL from test split using INT8 ONNX Student mode (and test missing-scheme prefix)
        r_phish = client.post("/api/v1/scan", json={"url": phish_url, "inference_mode": "onnx_student"})
        assert r_phish.status_code == 200
        phish_data = r_phish.json()
        assert phish_data["model_mode"] == "onnx_student"
        assert phish_data["model_version"] == "2.0.0"
        assert phish_data["verdict_source"] in ("model", "guard_override")
        assert phish_data["model_latency_ms"] >= 0.0
        assert phish_data["latency_ms"] >= phish_data["model_latency_ms"]

        # 3. Missing-scheme normalization ("example.org/login" -> "http://example.org/login") & separate rule overlay
        r_no_scheme = client.post("/api/v1/scan", json={"url": "paypal-verify-test.example.org/login", "inference_mode": "onnx_student"})
        assert r_no_scheme.status_code == 200
        no_scheme_data = r_no_scheme.json()
        assert no_scheme_data["url"].startswith("http://")
        assert any(t.get("rule_flagged") for t in no_scheme_data["tokens"])

        # 4. Verify Audit Logs stored the Google scan with query parameter redacted!
        r_logs = client.get("/api/v1/logs", params={"limit": 20, "search": "google.com"})
        assert r_logs.status_code == 200
        logs = r_logs.json()
        assert len(logs) >= 1
        matching = [item for item in logs if item["id"] == good_data["id"]]
        assert len(matching) == 1
        assert "superSensitiveToken999" not in matching[0]["url"]
        assert matching[0]["query_redacted"] is True


def test_batch_feedback_and_analytics_endpoints(monkeypatch):
    # Stub heavy transformer extractor inside batch loop so multi-URL API test finishes in <1s
    orig_trans = inference_service.explainability_engine.trans_embedder
    monkeypatch.setattr(
        inference_service.explainability_engine,
        "trans_embedder",
        SimpleNamespace(extract_contextual_sequence=lambda toks, raw_url=None: np.zeros((128, 128), dtype=np.float32)),
    )
    try:
        with TestClient(app) as client:
            # Batch JSON endpoint
            r_batch = client.post(
                "/api/v1/batch",
                json={
                    "urls": [
                        "https://www.google.com/?token=batchsecret",
                        "https://sites.google.com/view/paypal-verify",
                    ],
                    "inference_mode": "onnx_student",
                },
            )
            assert r_batch.status_code == 200
            b_data = r_batch.json()
            assert b_data["total_urls"] == 2
            assert b_data["phishing_count"] >= 1
            assert len(b_data["results"]) == 2

            # Stored batch job in DB must also have redacted query string
            stored_job = inference_service.db.get_batch_job(b_data["job_id"])
            assert stored_job is not None
            assert "batchsecret" not in stored_job["results"][0]["url"]

            # Analyst feedback endpoint
            r_fb = client.post(
                "/api/v1/feedback",
                json={
                    "scan_id": b_data["results"][0]["id"],
                    "url": "https://www.google.com/?user=alice",
                    "predicted_verdict": "legitimate",
                    "corrected_verdict": "legitimate",
                    "notes": "Verified clean in Phase 8 API test",
                },
            )
            assert r_fb.status_code == 200
            assert r_fb.json()["status"] == "success"

            # Stored feedback query redacted
            fb_list = client.get("/api/v1/feedback").json()
            assert len(fb_list) >= 1
            assert "alice" not in fb_list[0]["url"]

            # Analytics overview reflects scans, feedback, and DB health
            r_an = client.get("/api/v1/analytics")
            assert r_an.status_code == 200
            an = r_an.json()
            assert an["total_scans"] >= 2
            assert an["feedback_count"] >= 1
            assert "using_in_memory_fallback" in an["db_status"]
    finally:
        inference_service.explainability_engine.trans_embedder = orig_trans


def test_chrome_extension_and_dashboard_hygiene():
    manifest = json.loads((ROOT_DIR / "chrome_extension" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["permissions"] == ["activeTab", "storage"]
    assert "<all_urls>" not in manifest.get("host_permissions", [])
    assert "content_scripts" not in manifest

    popup_js = (ROOT_DIR / "chrome_extension" / "popup.js").read_text(encoding="utf-8")
    assert "simulateFallbackScan" not in popup_js
    assert "Backend unreachable" in popup_js

    dash_jsx = (ROOT_DIR / "frontend" / "src" / "pages" / "DashboardPage.jsx").read_text(encoding="utf-8")
    assert "getModelBenchmarks" in dash_jsx
    assert "IEEE Paper (Reported)" in dash_jsx
    assert "1,340 Blocked" not in dash_jsx
    assert "96.9% Acc" not in dash_jsx
    assert "using_in_memory_fallback" in dash_jsx
