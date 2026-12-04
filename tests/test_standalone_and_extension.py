"""
Verification tests for standalone raw-URL distilled student (<50 ms E2E CPU target),
INT8 ONNX export/parity, and Chrome extension offline WASM/encoder bundles.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
import torch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from ml_pipeline.config import ARTIFACTS_DIR, CHECKPOINTS_DIR, ONNX_DIR
from ml_pipeline.models.raw_student import (
    CHAR_VOCAB_SIZE,
    MAX_CHAR_LEN,
    StandaloneRawStudent1DCNN,
    encode_raw_url_chars,
    encode_url_batch_chars,
)
from ml_pipeline.preprocessing.free_host_analyzer import FreeHostAnalyzer
from ml_pipeline.preprocessing.homoglyph_guard import HomoglyphGuard
from ml_pipeline.preprocessing.lexical_entropy import LexicalEntropyAnalyzer
from ml_pipeline.preprocessing.url_sanitizer import URLSanitizer


def test_standalone_student_artifacts_and_sub_50ms_e2e_latency():
    fp32_path = ONNX_DIR / "standalone_student_fp32.onnx"
    int8_path = ONNX_DIR / "standalone_student_int8.onnx"
    cfg_path = ONNX_DIR / "standalone_student_config.json"
    pt_path = CHECKPOINTS_DIR / "standalone_student.pt"
    report_path = ARTIFACTS_DIR / "reports" / "standalone_student_report.json"

    for p in (fp32_path, int8_path, cfg_path, pt_path, report_path):
        assert p.exists(), f"Missing standalone artifact: {p}"

    onnx.checker.check_model(str(fp32_path))
    onnx.checker.check_model(str(int8_path))
    assert int8_path.stat().st_size < fp32_path.stat().st_size

    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["e2e_cpu_latency_int8"]["avg_ms"] < 50.0
    assert report["e2e_cpu_latency_int8"]["p95_ms"] < 50.0
    assert report["distilled_student_onnx_int8_test_05"]["accuracy"] > 0.90

    # Live single-URL raw-string E2E timing check on INT8 ONNX
    sess = ort.InferenceSession(str(int8_path), providers=["CPUExecutionProvider"])
    san = URLSanitizer()
    hg = HomoglyphGuard()
    fh = FreeHostAnalyzer(enable_short_url_expansion=False)
    lex = LexicalEntropyAnalyzer()

    test_urls = [
        "https://www.google.com",
        "http://paypal-verify.evil.xyz/login",
        "https://sites.google.com/view/paypal-login",
        "http://192.168.1.50/admin",
    ]
    lat_ms = []
    for i in range(40):
        u = test_urls[i % len(test_urls)]
        t0 = time.perf_counter()
        c_ids = encode_url_batch_chars([u], max_len=MAX_CHAR_LEN)
        parsed = san.parse_url(u)
        l = lex.analyze(u, parsed)
        h = hg.analyze(u)
        f = fh.analyze(u, parsed, allow_network_expansion=False)
        aux = np.array([[
            l["lexical_risk_score"],
            h["homoglyph_risk_score"],
            f["free_hosting_risk_score"],
            1.0 if l["is_brand_spoof"] else 0.0,
            1.0 if l["is_ip_host"] else 0.0,
            float(l["shannon_entropy"]["domain"]) / 8.0,
        ]], dtype=np.float32)
        out = sess.run(None, {"char_ids": c_ids, "aux_features": aux})[0]
        assert np.isfinite(out).all()
        if i >= 5:
            lat_ms.append((time.perf_counter() - t0) * 1000.0)

    assert float(np.mean(lat_ms)) < 50.0
    assert float(np.percentile(lat_ms, 95)) < 50.0


def test_raw_url_char_encoding_and_chrome_extension_bundle():
    ids = encode_raw_url_chars("https://example.com/a\u00e9")
    assert ids.shape == (MAX_CHAR_LEN,)
    assert ids.dtype == np.int64
    assert int(ids.max()) < CHAR_VOCAB_SIZE

    ext_dir = ROOT_DIR / "chrome_extension"
    for rel in (
        "manifest.json",
        "popup.html",
        "popup.js",
        "raw_url_encoder.js",
        "url_risk_guards.js",
        "local_onnx_engine.js",
        "models/standalone_student_int8.onnx",
        "models/standalone_student_v2_int8.onnx",
        "vendor/ort.wasm.min.mjs",
        "vendor/ort-wasm-simd-threaded.mjs",
        "vendor/ort-wasm-simd-threaded.wasm",
    ):
        assert (ext_dir / rel).exists(), f"Missing Chrome extension offline asset: {rel}"

    v2_report_path = ARTIFACTS_DIR / "reports" / "standalone_student_v2_report.json"
    assert v2_report_path.exists()
    v2_rep = json.loads(v2_report_path.read_text(encoding="utf-8"))
    assert v2_rep["e2e_cpu_latency_int8"]["avg_ms"] < 50.0
    assert v2_rep["splits"]["external_benchmark"]["v2_standalone_int8_val_th"]["accuracy"] > 0.80

    manifest = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
    assert "wasm-unsafe-eval" in manifest.get("content_security_policy", {}).get("extension_pages", "")
