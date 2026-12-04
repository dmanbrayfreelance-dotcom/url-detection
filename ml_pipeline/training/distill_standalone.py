"""
Phase 4 Standalone Raw-URL Student Training, Knowledge Distillation, ONNX Export (FP32 + INT8),
Parity Check, and CPU Latency Benchmark.

Trains two variants strictly on `data/processed/train.csv` with val-based checkpoint/threshold selection:
  1. Standalone Student WITHOUT distillation (hard labels only) -> `standalone_student_nodistill.pt`
  2. Standalone Student WITH Knowledge Distillation from Enhanced Teacher soft logits -> `standalone_student.pt`

Exports:
  - `ml_pipeline/artifacts/onnx/standalone_student_fp32.onnx`
  - `ml_pipeline/artifacts/onnx/standalone_student_int8.onnx`
  - `ml_pipeline/artifacts/onnx/standalone_student_config.json`

Zero Transformer or Teacher dependency at inference time.
"""
import argparse
import csv
import json
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import onnx
import onnxruntime as ort
from onnxruntime.quantization import QuantType, quantize_dynamic
from onnxruntime.quantization.shape_inference import quant_pre_process
import torch
import torch.nn as nn
import torch.optim as optim
from torch.utils.data import DataLoader, TensorDataset

from ..config import ARTIFACTS_DIR, CHECKPOINTS_DIR, DATA_DIR, ONNX_DIR, SEED
from ..models.raw_student import (
    CHAR_VOCAB_SIZE,
    MAX_CHAR_LEN,
    StandaloneRawStudent1DCNN,
    encode_url_batch_chars,
)
from ..models.student_distiller import DistillationLoss
from ..preprocessing.free_host_analyzer import FreeHostAnalyzer
from ..preprocessing.homoglyph_guard import HomoglyphGuard
from ..preprocessing.lexical_entropy import LexicalEntropyAnalyzer
from ..preprocessing.url_sanitizer import URLSanitizer
from .evaluate import compute_classification_metrics

CACHE_DIR = ARTIFACTS_DIR / "cache"
REPORTS_DIR = ARTIFACTS_DIR / "reports"
PROCESSED_DIR = DATA_DIR / "processed"


def load_raw_split(split: str) -> Tuple[List[str], np.ndarray]:
    path = PROCESSED_DIR / f"{split}.csv"
    urls, labels = [], []
    with open(path, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            urls.append(row["url"].strip())
            labels.append(int(row["label"]))
    return urls, np.array(labels, dtype=np.float32)


def compute_aux_batch(urls: List[str], split_name: Optional[str] = None) -> np.ndarray:
    if split_name:
        cache_p = CACHE_DIR / f"aux_{split_name}.npy"
        if cache_p.exists():
            arr = np.load(cache_p)
            if arr.shape == (len(urls), 6):
                return arr.astype(np.float32)

    s = URLSanitizer()
    hg = HomoglyphGuard()
    fh = FreeHostAnalyzer(enable_short_url_expansion=False)
    lex = LexicalEntropyAnalyzer()

    aux = np.zeros((len(urls), 6), dtype=np.float32)
    for i, u in enumerate(urls):
        p = s.parse_url(u)
        l = lex.analyze(u, p)
        h = hg.analyze(u)
        f = fh.analyze(u, p, allow_network_expansion=False)
        aux[i] = [
            float(l["lexical_risk_score"]),
            float(h["homoglyph_risk_score"]),
            float(f["free_hosting_risk_score"]),
            1.0 if l["is_brand_spoof"] else 0.0,
            1.0 if l["is_ip_host"] else 0.0,
            float(l["shannon_entropy"]["domain"]) / 8.0,
        ]
    if split_name:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        np.save(CACHE_DIR / f"aux_{split_name}.npy", aux)
    return aux


def select_val_threshold(y_val: np.ndarray, probs: np.ndarray) -> float:
    """Selects optimal F1 decision threshold strictly on validation split."""
    best_th, best_f1 = 0.50, -1.0
    for th in np.linspace(0.30, 0.70, 41):
        pred = (probs >= th).astype(int)
        tp = int(np.sum((pred == 1) & (y_val == 1)))
        fp = int(np.sum((pred == 1) & (y_val == 0)))
        fn = int(np.sum((pred == 0) & (y_val == 1)))
        prec = tp / max(1, tp + fp)
        rec = tp / max(1, tp + fn)
        f1 = (2 * prec * rec) / max(1e-9, prec + rec)
        if f1 > best_f1:
            best_f1 = f1
            best_th = float(round(float(th), 3))
    return best_th


def export_and_quantize_standalone(model: StandaloneRawStudent1DCNN) -> Tuple[Path, Path]:
    ONNX_DIR.mkdir(parents=True, exist_ok=True)
    fp32_path = ONNX_DIR / "standalone_student_fp32.onnx"
    int8_path = ONNX_DIR / "standalone_student_int8.onnx"
    cfg_path = ONNX_DIR / "standalone_student_config.json"

    model.eval()
    dummy_ids = torch.zeros((1, MAX_CHAR_LEN), dtype=torch.int64)
    dummy_aux = torch.zeros((1, 6), dtype=torch.float32)

    torch.onnx.export(
        model,
        (dummy_ids, dummy_aux),
        str(fp32_path),
        input_names=["char_ids", "aux_features"],
        output_names=["logits"],
        dynamic_axes={"char_ids": {0: "batch_size"}, "aux_features": {0: "batch_size"}, "logits": {0: "batch_size"}},
        opset_version=14,
        dynamo=False,
    )
    onnx.checker.check_model(str(fp32_path))

    with tempfile.TemporaryDirectory() as tmp_dir:
        prep_path = Path(tmp_dir) / "standalone_prep.onnx"
        quant_pre_process(str(fp32_path), str(prep_path), skip_symbolic_shape=True)
        quantize_dynamic(str(prep_path), str(int8_path), weight_type=QuantType.QUInt8)
    onnx.checker.check_model(str(int8_path))

    cfg = model.get_config()
    cfg["fp32_onnx"] = fp32_path.name
    cfg["int8_onnx"] = int8_path.name
    cfg["encoding"] = "utf8_ascii_char_ids_0pad_2to96_ascii_97to127_nonascii"
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return fp32_path, int8_path


def run_standalone_distillation(epochs: int = 15, batch_size: int = 64, temperature: float = 3.0, alpha: float = 0.6) -> Dict:
    torch.manual_seed(SEED)
    np.random.seed(SEED)

    t_logits_train_path = CACHE_DIR / "teacher_logits_train.npy"
    t_logits_val_path = CACHE_DIR / "teacher_logits_val.npy"
    if not t_logits_train_path.exists() or not t_logits_val_path.exists():
        raise FileNotFoundError(
            "Missing precomputed teacher logits (teacher_logits_train.npy / teacher_logits_val.npy). "
            "Run Phase 3 Enhanced Teacher training & logit caching first."
        )

    tr_urls, y_tr = load_raw_split("train")
    va_urls, y_va = load_raw_split("val")
    te_urls, y_te = load_raw_split("test")
    ext_urls, y_ext = load_raw_split("external_benchmark")

    x_tr = torch.from_numpy(encode_url_batch_chars(tr_urls))
    x_va = torch.from_numpy(encode_url_batch_chars(va_urls))
    x_te = torch.from_numpy(encode_url_batch_chars(te_urls))
    x_ext = torch.from_numpy(encode_url_batch_chars(ext_urls))

    aux_tr = torch.from_numpy(compute_aux_batch(tr_urls, "train"))
    aux_va = torch.from_numpy(compute_aux_batch(va_urls, "val"))
    aux_te = torch.from_numpy(compute_aux_batch(te_urls, "test"))
    aux_ext = torch.from_numpy(compute_aux_batch(ext_urls, "external_benchmark"))

    t_log_tr = torch.from_numpy(np.load(t_logits_train_path).astype(np.float32))
    t_log_va = torch.from_numpy(np.load(t_logits_val_path).astype(np.float32))

    pos_weight = torch.tensor([float((y_tr == 0).sum() / max(1, (y_tr == 1).sum()))], dtype=torch.float32)

    def _train_one(use_kd: bool, ckpt_name: str) -> Tuple[StandaloneRawStudent1DCNN, Dict]:
        torch.manual_seed(SEED)
        model = StandaloneRawStudent1DCNN(aux_dim=6)
        opt = optim.Adam(model.parameters(), lr=1e-3, weight_decay=1e-4)
        kd_crit = DistillationLoss(temperature=temperature, alpha=alpha, pos_weight=pos_weight)
        bce_crit = nn.BCEWithLogitsLoss(pos_weight=pos_weight)

        ds_tr = TensorDataset(x_tr, aux_tr, torch.from_numpy(y_tr), t_log_tr)
        ds_va = TensorDataset(x_va, aux_va, torch.from_numpy(y_va), t_log_va)
        dl_tr = DataLoader(ds_tr, batch_size=batch_size, shuffle=True)
        dl_va = DataLoader(ds_va, batch_size=batch_size, shuffle=False)

        best_val = float("inf")
        best_state = None
        t0 = time.perf_counter()
        for ep in range(1, epochs + 1):
            model.train()
            for bx, ba, by, bt in dl_tr:
                opt.zero_grad()
                out = model(bx, ba)
                loss = kd_crit(out, bt.unsqueeze(1), by.unsqueeze(1)) if use_kd else bce_crit(out, by.unsqueeze(1))
                loss.backward()
                opt.step()

            model.eval()
            v_loss = 0.0
            with torch.no_grad():
                for bx, ba, by, bt in dl_va:
                    out = model(bx, ba)
                    l = kd_crit(out, bt.unsqueeze(1), by.unsqueeze(1)) if use_kd else bce_crit(out, by.unsqueeze(1))
                    v_loss += float(l.item()) * bx.size(0)
            v_loss /= len(ds_va)
            if v_loss < best_val:
                best_val = v_loss
                best_state = {k: v.cpu().clone() for k, v in model.state_dict().items()}

        train_sec = round(time.perf_counter() - t0, 2)
        assert best_state is not None
        model.load_state_dict(best_state)
        model.eval()
        torch.save({"model_state_dict": best_state, "model_kwargs": model.get_config()}, str(CHECKPOINTS_DIR / ckpt_name))

        with torch.no_grad():
            va_probs = torch.sigmoid(model(x_va, aux_va)).squeeze(-1).numpy()
            te_probs = torch.sigmoid(model(x_te, aux_te)).squeeze(-1).numpy()
            ext_probs = torch.sigmoid(model(x_ext, aux_ext)).squeeze(-1).numpy()

        th = select_val_threshold(y_va, va_probs)
        return model, {
            "train_sec": train_sec,
            "val_threshold": th,
            "test_metrics_05": compute_classification_metrics(y_te, te_probs, threshold=0.5),
            "test_metrics_val_th": compute_classification_metrics(y_te, te_probs, threshold=th),
            "external_metrics_05": compute_classification_metrics(y_ext, ext_probs, threshold=0.5),
            "external_metrics_val_th": compute_classification_metrics(y_ext, ext_probs, threshold=th),
        }

    _, nodistill_res = _train_one(use_kd=False, ckpt_name="standalone_student_nodistill.pt")
    kd_model, kd_res = _train_one(use_kd=True, ckpt_name="standalone_student.pt")

    fp32_path, int8_path = export_and_quantize_standalone(kd_model)

    # Verify ONNX parity and INT8/FP32 metrics + latency
    sess_fp32 = ort.InferenceSession(str(fp32_path), providers=["CPUExecutionProvider"])
    sess_int8 = ort.InferenceSession(str(int8_path), providers=["CPUExecutionProvider"])

    with torch.no_grad():
        pt_logits = kd_model(x_te, aux_te).numpy().reshape(-1)
    fp32_logits = sess_fp32.run(None, {"char_ids": x_te.numpy(), "aux_features": aux_te.numpy()})[0].reshape(-1)
    int8_logits = sess_int8.run(None, {"char_ids": x_te.numpy(), "aux_features": aux_te.numpy()})[0].reshape(-1)

    fp32_probs = 1.0 / (1.0 + np.exp(-np.clip(fp32_logits, -60, 60)))
    int8_probs = 1.0 / (1.0 + np.exp(-np.clip(int8_logits, -60, 60)))
    ext_int8_logits = sess_int8.run(None, {"char_ids": x_ext.numpy(), "aux_features": aux_ext.numpy()})[0].reshape(-1)
    ext_int8_probs = 1.0 / (1.0 + np.exp(-np.clip(ext_int8_logits, -60, 60)))

    # Complete raw-URL E2E CPU latency benchmark (encoding + guards + ONNX forward on 200 unseen test URLs)
    s = URLSanitizer()
    hg = HomoglyphGuard()
    fh = FreeHostAnalyzer(enable_short_url_expansion=False)
    lex = LexicalEntropyAnalyzer()

    def _bench_e2e(sess) -> Dict:
        lats = []
        for u in te_urls[:210]:
            t0 = time.perf_counter()
            c_ids = encode_url_batch_chars([u])
            p = s.parse_url(u)
            l = lex.analyze(u, p)
            h = hg.analyze(u)
            f = fh.analyze(u, p, allow_network_expansion=False)
            a = np.array([[l["lexical_risk_score"], h["homoglyph_risk_score"], f["free_hosting_risk_score"],
                           1.0 if l["is_brand_spoof"] else 0.0, 1.0 if l["is_ip_host"] else 0.0,
                           float(l["shannon_entropy"]["domain"]) / 8.0]], dtype=np.float32)
            _ = sess.run(None, {"char_ids": c_ids, "aux_features": a})
            lats.append((time.perf_counter() - t0) * 1000.0)
        lats = lats[10:]
        return {
            "n_urls": len(lats),
            "avg_ms": round(float(np.mean(lats)), 3),
            "median_ms": round(float(np.median(lats)), 3),
            "p95_ms": round(float(np.percentile(lats, 95)), 3),
        }

    report = {
        "params": sum(p.numel() for p in kd_model.parameters()),
        "sizes_bytes": {
            "pytorch_pt": (CHECKPOINTS_DIR / "standalone_student.pt").stat().st_size,
            "onnx_fp32": fp32_path.stat().st_size,
            "onnx_int8": int8_path.stat().st_size,
        },
        "parity": {
            "fp32_max_logit_diff": float(np.max(np.abs(pt_logits - fp32_logits))),
            "int8_max_prob_diff": float(np.max(np.abs((1.0 / (1.0 + np.exp(-pt_logits))) - int8_probs))),
        },
        "no_distill_student": nodistill_res,
        "distilled_student_pytorch": kd_res,
        "distilled_student_onnx_fp32_test_05": compute_classification_metrics(y_te, fp32_probs, threshold=0.5),
        "distilled_student_onnx_int8_test_05": compute_classification_metrics(y_te, int8_probs, threshold=0.5),
        "distilled_student_onnx_int8_external_05": compute_classification_metrics(y_ext, ext_int8_probs, threshold=0.5),
        "e2e_cpu_latency_fp32": _bench_e2e(sess_fp32),
        "e2e_cpu_latency_int8": _bench_e2e(sess_int8),
    }
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / "standalone_student_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=15)
    parser.add_argument("--batch-size", type=int, default=64)
    args = parser.parse_args()
    res = run_standalone_distillation(epochs=args.epochs, batch_size=args.batch_size)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
