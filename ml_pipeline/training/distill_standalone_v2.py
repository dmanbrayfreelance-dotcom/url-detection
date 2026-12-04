"""
Phase 10 Task 1 & 2: Generalization-Improved Standalone Raw-URL Student (V2) Training,
ONNX FP32/INT8 Export, Validation Selection, Untouched Independent Benchmark Evaluation,
and E2E CPU Latency Verification.

Design guarantees:
  - Distillation loss (`paper_teacher_logits_train.npy`) applied STRICTLY to PhiUSIIL train samples
    that have genuine cached Paper Teacher outputs (`has_teacher == 1`).
  - External development samples (`ext_dev_train.csv`, 0 host/reg-domain overlap with test sets)
    use pure supervised BCEWithLogitsLoss (`has_teacher == 0`).
  - Checkpointing & decision threshold selected strictly on combined validation splits
    (`val.csv` + `ext_dev_val.csv`).
  - `external_benchmark.csv` and `fresh_external_benchmark.csv` remain UNTOUCHED until final eval.
"""
import argparse
import csv
import json
import tempfile
import time
import urllib.parse
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import onnx
import onnxruntime as ort
from onnxruntime.quantization import QuantType, quantize_dynamic
from onnxruntime.quantization.shape_inference import quant_pre_process
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
import torch
import torch.nn as nn
import torch.nn.functional as F
import torch.optim as optim
from torch.utils.data import DataLoader, TensorDataset, WeightedRandomSampler

from ..config import ARTIFACTS_DIR, CHECKPOINTS_DIR, DATA_DIR, ONNX_DIR, SEED
from ..models.raw_student import MAX_CHAR_LEN, encode_url_batch_chars
from ..models.raw_student_v2 import StandaloneRawStudentV2, encode_canonical_batch_chars
from ..preprocessing.free_host_analyzer import FreeHostAnalyzer
from ..preprocessing.homoglyph_guard import HomoglyphGuard
from ..preprocessing.lexical_entropy import LexicalEntropyAnalyzer
from ..preprocessing.url_sanitizer import URLSanitizer
from .distill_standalone import compute_aux_batch, load_raw_split
from .evaluate import compute_classification_metrics

CACHE_DIR = ARTIFACTS_DIR / "cache"
REPORTS_DIR = ARTIFACTS_DIR / "reports"
PROCESSED_DIR = DATA_DIR / "processed"


def _reg_domain(url: str) -> str:
    s = url if "://" in url else "http://" + url
    h = (urllib.parse.urlsplit(s).hostname or "").lower().removeprefix("www.")
    parts = [p for p in h.split(".") if p]
    if len(parts) <= 2:
        return h
    if parts[-2] in {"co", "com", "org", "net", "edu", "gov", "ac"} and len(parts[-1]) == 2 and len(parts) >= 3:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _eval_full(y_true: np.ndarray, probs: np.ndarray, threshold: float = 0.5) -> Dict:
    m = compute_classification_metrics(y_true, probs, threshold=threshold)
    cm = m["confusion_matrix"]
    m["false_negative_rate"] = round(cm["fn"] / max(1, cm["fn"] + cm["tp"]), 4)
    m["pr_auc"] = round(float(average_precision_score(y_true.astype(int), probs)), 4)
    return m


def _select_balanced_val_threshold(
    y_phi_val: np.ndarray, p_phi_val: np.ndarray,
    y_ext_val: np.ndarray, p_ext_val: np.ndarray,
) -> float:
    best_th, best_score = 0.50, -1.0
    for th in np.linspace(0.30, 0.70, 41):
        m1 = compute_classification_metrics(y_phi_val, p_phi_val, threshold=float(th))
        m2 = compute_classification_metrics(y_ext_val, p_ext_val, threshold=float(th))
        score = 0.4 * m1["f1_score"] + 0.6 * m2["f1_score"]
        if score > best_score:
            best_score = score
            best_th = float(round(float(th), 3))
    return best_th


def export_v2_onnx(model: StandaloneRawStudentV2) -> Tuple[Path, Path]:
    ONNX_DIR.mkdir(parents=True, exist_ok=True)
    fp32_path = ONNX_DIR / "standalone_student_v2_fp32.onnx"
    int8_path = ONNX_DIR / "standalone_student_v2_int8.onnx"
    cfg_path = ONNX_DIR / "standalone_student_v2_config.json"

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
        prep_path = Path(tmp_dir) / "v2_prep.onnx"
        quant_pre_process(str(fp32_path), str(prep_path), skip_symbolic_shape=True)
        quantize_dynamic(str(prep_path), str(int8_path), weight_type=QuantType.QUInt8)
    onnx.checker.check_model(str(int8_path))

    cfg = model.get_config()
    cfg["fp32_onnx"] = fp32_path.name
    cfg["int8_onnx"] = int8_path.name
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return fp32_path, int8_path


def run_v2_training_and_benchmark(epochs: int = 16, batch_size: int = 64, patience: int = 4) -> Dict:
    torch.manual_seed(SEED)
    np.random.seed(SEED)

    paper_lgt_path = CACHE_DIR / "paper_teacher_logits_train.npy"
    if not paper_lgt_path.exists():
        raise FileNotFoundError(f"Missing Paper Teacher logits at {paper_lgt_path}")

    # Load training splits (PhiUSIIL train + hostname/regdomain-disjoint ext_dev_train)
    phi_tr_u, phi_tr_y = load_raw_split("train")
    phi_va_u, phi_va_y = load_raw_split("val")
    ext_tr_u, ext_tr_y = load_raw_split("ext_dev_train")
    ext_va_u, ext_va_y = load_raw_split("ext_dev_val")

    # Registrable-domain check on ext_dev splits against test/external_benchmark/fresh_external_benchmark
    held_regs = set()
    for sp in ("test", "external_benchmark", "fresh_external_benchmark"):
        if (PROCESSED_DIR / f"{sp}.csv").exists():
            u_sp, _ = load_raw_split(sp)
            held_regs.update(_reg_domain(u) for u in u_sp)
    ext_tr_regs = {_reg_domain(u) for u in ext_tr_u}
    ext_va_regs = {_reg_domain(u) for u in ext_va_u}
    print(
        f"Registrable-domain overlap check: ext_dev_train vs held-out={len(ext_tr_regs & held_regs)} | "
        f"ext_dev_val vs held-out={len(ext_va_regs & held_regs)}"
    )

    # Canonicalize URLs for CNN input while keeping raw URLs intact for aux security guards
    x_phi_tr = encode_canonical_batch_chars(phi_tr_u)
    x_ext_tr = encode_canonical_batch_chars(ext_tr_u)
    x_phi_va = torch.from_numpy(encode_canonical_batch_chars(phi_va_u))
    x_ext_va = torch.from_numpy(encode_canonical_batch_chars(ext_va_u))

    aux_phi_tr = compute_aux_batch(phi_tr_u, "train")
    aux_ext_tr = compute_aux_batch(ext_tr_u, "ext_dev_train")
    aux_phi_va = torch.from_numpy(compute_aux_batch(phi_va_u, "val"))
    aux_ext_va = torch.from_numpy(compute_aux_batch(ext_va_u, "ext_dev_val"))

    paper_lgt_tr = np.load(paper_lgt_path).astype(np.float32)
    assert len(paper_lgt_tr) == len(phi_tr_u)

    # Concatenate train splits cleanly; track teacher availability mask strictly
    all_x_tr = torch.from_numpy(np.concatenate([x_phi_tr, x_ext_tr], axis=0))
    all_aux_tr = torch.from_numpy(np.concatenate([aux_phi_tr, aux_ext_tr], axis=0))
    all_y_tr = torch.from_numpy(np.concatenate([phi_tr_y, ext_tr_y], axis=0))
    all_t_lgt = torch.from_numpy(np.concatenate([paper_lgt_tr, np.zeros(len(ext_tr_u), dtype=np.float32)], axis=0))
    has_teacher = torch.from_numpy(
        np.concatenate([np.ones(len(phi_tr_u), dtype=np.float32), np.zeros(len(ext_tr_u), dtype=np.float32)], axis=0)
    )

    # Balance source representation (50% PhiUSIIL, 50% external dev) without touching test splits
    w_phi = 1.0 / len(phi_tr_u)
    w_ext = 1.0 / len(ext_tr_u)
    sample_weights = torch.from_numpy(
        np.concatenate([np.full(len(phi_tr_u), w_phi), np.full(len(ext_tr_u), w_ext)], axis=0)
    ).double()
    gen = torch.Generator().manual_seed(SEED)
    sampler = WeightedRandomSampler(sample_weights, num_samples=len(all_y_tr), replacement=True, generator=gen)

    dl_tr = DataLoader(
        TensorDataset(all_x_tr, all_aux_tr, all_y_tr, all_t_lgt, has_teacher),
        batch_size=batch_size,
        sampler=sampler,
    )

    model = StandaloneRawStudentV2(aux_dim=6, dropout_rate=0.25)
    opt = optim.AdamW(model.parameters(), lr=1.2e-3, weight_decay=5e-4)
    scheduler = optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)

    temperature = 3.0
    alpha = 0.5  # Applied ONLY when has_teacher == 1.0 (PhiUSIIL samples)

    best_score = -1.0
    best_state = None
    best_epoch = 0
    no_imp = 0
    t_train0 = time.perf_counter()

    for ep in range(1, epochs + 1):
        model.train()
        for bx, ba, by, bt, hm in dl_tr:
            opt.zero_grad()
            logits = model(bx, ba).squeeze(-1)
            hard_bce = F.binary_cross_entropy_with_logits(logits, by, reduction="none")

            # Paper Teacher KD loss applied strictly where genuine teacher logits exist (hm == 1)
            p_t = torch.sigmoid(bt / temperature)
            kd_bce = F.binary_cross_entropy_with_logits(logits / temperature, p_t, reduction="none") * (temperature * temperature)
            sample_loss = torch.where(
                hm > 0.5,
                alpha * kd_bce + (1.0 - alpha) * hard_bce,
                hard_bce,
            )
            loss = sample_loss.mean()
            loss.backward()
            opt.step()
        scheduler.step()

        model.eval()
        with torch.no_grad():
            p_phi_v = torch.sigmoid(model(x_phi_va, aux_phi_va)).squeeze(-1).numpy()
            p_ext_v = torch.sigmoid(model(x_ext_va, aux_ext_va)).squeeze(-1).numpy()
        m_phi = compute_classification_metrics(phi_va_y, p_phi_v, threshold=0.5)
        m_ext = compute_classification_metrics(ext_va_y, p_ext_v, threshold=0.5)
        comb_score = 0.4 * m_phi["f1_score"] + 0.6 * m_ext["f1_score"]
        print(
            f"  [Standalone V2] Ep {ep:02d}/{epochs:02d} | phi_val_acc={m_phi['accuracy']*100:.2f}% "
            f"phi_f1={m_phi['f1_score']*100:.2f}% | ext_dev_val_acc={m_ext['accuracy']*100:.2f}% "
            f"ext_val_f1={m_ext['f1_score']*100:.2f}%",
            flush=True,
        )
        if comb_score > best_score + 1e-4:
            best_score = comb_score
            best_epoch = ep
            best_state = {k: v.cpu().clone() for k, v in model.state_dict().items()}
            no_imp = 0
        else:
            no_imp += 1
            if no_imp >= patience:
                print(f"  [Standalone V2] Early stopping at epoch {ep} (best epoch {best_epoch})")
                break

    train_sec = round(time.perf_counter() - t_train0, 2)
    assert best_state is not None
    model.load_state_dict(best_state)
    model.eval()

    # Select threshold strictly on validation splits (val.csv + ext_dev_val.csv)
    with torch.no_grad():
        p_phi_v = torch.sigmoid(model(x_phi_va, aux_phi_va)).squeeze(-1).numpy()
        p_ext_v = torch.sigmoid(model(x_ext_va, aux_ext_va)).squeeze(-1).numpy()
    val_threshold = _select_balanced_val_threshold(phi_va_y, p_phi_v, ext_va_y, p_ext_v)

    ckpt_path = CHECKPOINTS_DIR / "standalone_student_v2.pt"
    torch.save({
        "model_state_dict": best_state,
        "model_kwargs": model.get_config(),
        "best_epoch": best_epoch,
        "val_threshold": val_threshold,
        "seed": SEED,
    }, str(ckpt_path))

    fp32_path, int8_path = export_v2_onnx(model)
    sess_fp32 = ort.InferenceSession(str(fp32_path), providers=["CPUExecutionProvider"])
    sess_int8 = ort.InferenceSession(str(int8_path), providers=["CPUExecutionProvider"])

    # Evaluate cleanly ONCE on untouched test splits + compare vs V1 & baselines
    splits_eval = {}
    for sp in ("test", "external_benchmark", "fresh_external_benchmark"):
        u_sp, y_sp = load_raw_split(sp)
        xc_sp = encode_canonical_batch_chars(u_sp)
        xr_sp = encode_url_batch_chars(u_sp)
        a_sp = compute_aux_batch(u_sp, sp)

        # V2 PyTorch, FP32 ONNX, INT8 ONNX
        with torch.no_grad():
            pt_l = model(torch.from_numpy(xc_sp), torch.from_numpy(a_sp)).squeeze(-1).numpy()
        fp_l = sess_fp32.run(None, {"char_ids": xc_sp, "aux_features": a_sp})[0].reshape(-1)
        q_l = sess_int8.run(None, {"char_ids": xc_sp, "aux_features": a_sp})[0].reshape(-1)

        pt_p = 1.0 / (1.0 + np.exp(-np.clip(pt_l, -60, 60)))
        fp_p = 1.0 / (1.0 + np.exp(-np.clip(fp_l, -60, 60)))
        q_p = 1.0 / (1.0 + np.exp(-np.clip(q_l, -60, 60)))

        # Original V1 INT8 ONNX for head-to-head comparison
        sess_v1 = ort.InferenceSession(str(ONNX_DIR / "standalone_student_int8.onnx"), providers=["CPUExecutionProvider"])
        v1_l = sess_v1.run(None, {"char_ids": xr_sp, "aux_features": a_sp})[0].reshape(-1)
        v1_p = 1.0 / (1.0 + np.exp(-np.clip(v1_l, -60, 60)))

        # Parity on first split (test)
        parity_info = {
            "fp32_max_logit_diff": float(np.max(np.abs(pt_l - fp_l))),
            "int8_max_prob_diff": float(np.max(np.abs(pt_p - q_p))),
        }

        splits_eval[sp] = {
            "samples": len(y_sp),
            "v1_standalone_int8_05": _eval_full(y_sp, v1_p, 0.5),
            "v2_standalone_pt_05": _eval_full(y_sp, pt_p, 0.5),
            "v2_standalone_fp32_05": _eval_full(y_sp, fp_p, 0.5),
            "v2_standalone_int8_05": _eval_full(y_sp, q_p, 0.5),
            "v2_standalone_int8_val_th": _eval_full(y_sp, q_p, val_threshold),
            "parity": parity_info,
        }

    # TF-IDF + LR baseline on fresh_external_benchmark (fitted strictly on PhiUSIIL train + ext_dev_train, plus PhiUSIIL-only baseline)
    tf_phi = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), max_features=30000, lowercase=True, sublinear_tf=True)
    clf_phi = LogisticRegression(max_iter=1000, class_weight="balanced", random_state=SEED, C=1.0)
    clf_phi.fit(tf_phi.fit_transform(phi_tr_u), phi_tr_y.astype(int))

    tf_mix = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), max_features=30000, lowercase=True, sublinear_tf=True)
    clf_mix = LogisticRegression(max_iter=1000, class_weight="balanced", random_state=SEED, C=1.0)
    clf_mix.fit(
        tf_mix.fit_transform(phi_tr_u + ext_tr_u),
        np.concatenate([phi_tr_y, ext_tr_y]).astype(int),
    )

    for sp in ("test", "external_benchmark", "fresh_external_benchmark"):
        u_sp, _ = load_raw_split(sp)
        _, y_sp = load_raw_split(sp)
        splits_eval[sp]["tfidf_phiusiil_only"] = _eval_full(y_sp, clf_phi.predict_proba(tf_phi.transform(u_sp))[:, 1], 0.5)
        splits_eval[sp]["tfidf_multisource"] = _eval_full(y_sp, clf_mix.predict_proba(tf_mix.transform(u_sp))[:, 1], 0.5)

    # E2E CPU Latency Benchmark across 200+ URLs (after warmup)
    s = URLSanitizer()
    hg = HomoglyphGuard()
    fh = FreeHostAnalyzer(enable_short_url_expansion=False)
    lex = LexicalEntropyAnalyzer()
    te_urls, _ = load_raw_split("test")
    ex_urls, _ = load_raw_split("external_benchmark")
    bench_urls = te_urls[:110] + ex_urls[:110]

    def _bench_e2e(sess) -> Dict:
        lats = []
        for idx, u in enumerate(bench_urls):
            t0 = time.perf_counter()
            c_ids = encode_canonical_batch_chars([u], max_len=MAX_CHAR_LEN)
            p = s.parse_url(u)
            l = lex.analyze(u, p)
            h = hg.analyze(u)
            f = fh.analyze(u, p, allow_network_expansion=False)
            a = np.array([[l["lexical_risk_score"], h["homoglyph_risk_score"], f["free_hosting_risk_score"],
                           1.0 if l["is_brand_spoof"] else 0.0, 1.0 if l["is_ip_host"] else 0.0,
                           float(l["shannon_entropy"]["domain"]) / 8.0]], dtype=np.float32)
            _ = sess.run(None, {"char_ids": c_ids, "aux_features": a})
            ms = (time.perf_counter() - t0) * 1000.0
            if idx >= 10:
                lats.append(ms)
        return {
            "n_urls": len(lats),
            "avg_ms": round(float(np.mean(lats)), 3),
            "median_ms": round(float(np.median(lats)), 3),
            "p95_ms": round(float(np.percentile(lats, 95)), 3),
        }

    report = {
        "train_sec": train_sec,
        "best_epoch": best_epoch,
        "val_threshold": val_threshold,
        "params": sum(p.numel() for p in model.parameters()),
        "sizes_bytes": {
            "pytorch_pt": ckpt_path.stat().st_size,
            "onnx_fp32": fp32_path.stat().st_size,
            "onnx_int8": int8_path.stat().st_size,
        },
        "e2e_cpu_latency_fp32": _bench_e2e(sess_fp32),
        "e2e_cpu_latency_int8": _bench_e2e(sess_int8),
        "splits": splits_eval,
    }
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / "standalone_student_v2_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=16)
    parser.add_argument("--batch-size", type=int, default=64)
    args = parser.parse_args()
    rep = run_v2_training_and_benchmark(epochs=args.epochs, batch_size=args.batch_size)
    print("\n=== SUMMARY V2 ===")
    print("Sizes:", rep["sizes_bytes"], "E2E INT8 ms:", rep["e2e_cpu_latency_int8"], "Val threshold:", rep["val_threshold"])
    for sp, sd in rep["splits"].items():
        v1 = sd["v1_standalone_int8_05"]
        v2 = sd["v2_standalone_int8_val_th"]
        v2_05 = sd["v2_standalone_int8_05"]
        print(
            f"  [{sp:25s}] V1@0.5 Acc={v1['accuracy']*100:5.2f}% FPR={v1['false_positive_rate']*100:5.2f}% AUC={v1['roc_auc']:.4f} | "
            f"V2@0.5 Acc={v2_05['accuracy']*100:5.2f}% FPR={v2_05['false_positive_rate']*100:5.2f}% AUC={v2_05['roc_auc']:.4f} | "
            f"V2@{rep['val_threshold']} Acc={v2['accuracy']*100:5.2f}% FPR={v2['false_positive_rate']*100:5.2f}% F1={v2['f1_score']*100:5.2f}%"
        )


if __name__ == "__main__":
    main()
