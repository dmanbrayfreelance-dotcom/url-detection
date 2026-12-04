"""
Phase 7 Knowledge Distillation, ONNX Export (FP32 + INT8), Parity Verification,
and CPU Size/Latency Benchmarking for TrackPhish Enhanced.

Implements Tasks 7.1-7.5:
  - Distills trained TrackPhish1DCNN (Enhanced Teacher, aux_dim=6) into compact
    StudentTrackPhishTorch using DistillationLoss(temperature=3.0, alpha=0.6)
  - Exports FP32 ONNX (`trackphish_student.onnx`) and verifies via `onnx.checker`
  - Dynamically quantizes to INT8 ONNX (`trackphish_student_int8.onnx`)
  - Verifies ONNX Runtime outputs match PyTorch within 1e-3 on 100 test URLs
  - Benchmarks model size (MB), 200-run CPU model-only latency (avg & p95),
    end-to-end single-URL latency breakdown, and held-out test Accuracy/F1
"""
import argparse
import gc
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
import torch
import torch.optim as optim
from torch.utils.data import DataLoader, Dataset

from ..config import ARTIFACTS_DIR, CHECKPOINTS_DIR, DEFAULT_MODEL_CONFIG, ONNX_DIR, SEED
from ..embeddings.static_embeddings import StaticEmbeddingExtractor
from ..embeddings.transformer_embeddings import ContextualTransformerExtractor
from ..models.student_distiller import (
    DistillationLoss,
    DistillationManager,
    StudentTrackPhishTorch,
    load_student_checkpoint,
)
from ..models.trackphish_1dcnn import load_teacher_checkpoint
from ..preprocessing.free_host_analyzer import FreeHostAnalyzer
from ..preprocessing.homoglyph_guard import HomoglyphGuard
from ..preprocessing.lexical_entropy import LexicalEntropyAnalyzer
from ..preprocessing.url_sanitizer import URLSanitizer
from .evaluate import compute_classification_metrics
from .train import TrackPhishDataset, load_urls_and_labels, set_seed

REPORTS_DIR = ARTIFACTS_DIR / "reports"


class DistillDataset(Dataset):
    """Wraps TrackPhishDataset with precomputed frozen Teacher logits aligned by index."""

    def __init__(self, base_ds: TrackPhishDataset, teacher_logits: np.ndarray):
        assert len(base_ds) == len(teacher_logits)
        self.base_ds = base_ds
        self.teacher_logits = teacher_logits.astype(np.float32)

    def __len__(self) -> int:
        return len(self.base_ds)

    def __getitem__(self, idx: int):
        x, aux, y = self.base_ds[idx]
        return x, aux, y, torch.tensor(self.teacher_logits[idx], dtype=torch.float32)


def compute_teacher_logits(
    teacher_model,
    dataset: TrackPhishDataset,
    batch_size: int = 64,
    device: str = "cpu",
) -> np.ndarray:
    teacher_model.eval()
    loader = DataLoader(dataset, batch_size=batch_size, shuffle=False, num_workers=0)
    chunks: List[np.ndarray] = []
    with torch.no_grad():
        for x, aux, _ in loader:
            logits, _ = teacher_model(x.to(device), aux.to(device))
            chunks.append(logits.squeeze(-1).cpu().numpy())
    return np.concatenate(chunks, axis=0).astype(np.float32)


def train_distilled_student(
    epochs: int = 12,
    batch_size: int = 64,
    lr: float = DEFAULT_MODEL_CONFIG.learning_rate,
    weight_decay: float = DEFAULT_MODEL_CONFIG.weight_decay,
    temperature: float = DEFAULT_MODEL_CONFIG.temperature,
    alpha: float = DEFAULT_MODEL_CONFIG.alpha_distillation,
    patience: int = 4,
) -> Tuple[StudentTrackPhishTorch, Dict]:
    set_seed(SEED)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    teacher_path = CHECKPOINTS_DIR / "trackphish_teacher_enhanced.pt"
    teacher_model = load_teacher_checkpoint(teacher_path, device=str(device))
    for p in teacher_model.parameters():
        p.requires_grad = False

    train_base = TrackPhishDataset("train", mode="enhanced")
    val_base = TrackPhishDataset("val", mode="enhanced")

    t_tr_p = ARTIFACTS_DIR / "cache" / "teacher_logits_train.npy"
    t_va_p = ARTIFACTS_DIR / "cache" / "teacher_logits_val.npy"
    if t_tr_p.exists() and t_va_p.exists():
        print("--> Reusing precomputed Enhanced Teacher logits from cache...")
        train_t_logits = np.load(t_tr_p).astype(np.float32)
        val_t_logits = np.load(t_va_p).astype(np.float32)
    else:
        print("--> Computing frozen Enhanced Teacher logits for train & val splits...")
        t_logits_start = time.perf_counter()
        train_t_logits = compute_teacher_logits(teacher_model, train_base, batch_size=batch_size, device=str(device))
        val_t_logits = compute_teacher_logits(teacher_model, val_base, batch_size=batch_size, device=str(device))
        print(f"    Precomputed teacher logits in {time.perf_counter() - t_logits_start:.2f}s")

    n_pos = float((train_base.labels == 1).sum())
    n_neg = float((train_base.labels == 0).sum())
    pos_weight_val = n_neg / max(1.0, n_pos)

    train_loader = DataLoader(DistillDataset(train_base, train_t_logits), batch_size=batch_size, shuffle=True, num_workers=0)
    val_loader = DataLoader(DistillDataset(val_base, val_t_logits), batch_size=batch_size, shuffle=False, num_workers=0)

    input_dim = int(train_base[0][0].shape[-1])
    student_kwargs = {
        "input_dim": input_dim,
        "student_filters": DEFAULT_MODEL_CONFIG.student_filters,
        "kernel_size": DEFAULT_MODEL_CONFIG.student_kernel,
        "student_dim": DEFAULT_MODEL_CONFIG.student_dim,
        "aux_dim": 6,
    }
    student = StudentTrackPhishTorch(**student_kwargs).to(device)
    criterion = DistillationLoss(
        temperature=temperature,
        alpha=alpha,
        pos_weight=torch.tensor([pos_weight_val], dtype=torch.float32, device=device),
    )
    optimizer = optim.Adam(student.parameters(), lr=lr, weight_decay=weight_decay)

    ckpt_path = CHECKPOINTS_DIR / "trackphish_student.pt"
    best_val_loss = float("inf")
    best_epoch = 0
    no_improve = 0
    history: List[Dict] = []

    print(
        f"\n=== Distilling StudentTrackPhishTorch (T={temperature}, alpha={alpha}, "
        f"pos_weight={pos_weight_val:.4f}, epochs={epochs}) ==="
    )
    train_t0 = time.perf_counter()

    for epoch in range(1, epochs + 1):
        ep_t0 = time.perf_counter()
        student.train()
        tr_loss_sum = 0.0
        tr_correct = 0
        tr_total = 0

        for x, aux, y, t_log in train_loader:
            x = x.to(device)
            aux = aux.to(device)
            y_col = y.unsqueeze(1).to(device)
            t_col = t_log.unsqueeze(1).to(device)

            optimizer.zero_grad()
            s_log = student(x, aux)
            loss = criterion(s_log, t_col, y_col)
            loss.backward()
            optimizer.step()

            tr_loss_sum += float(loss.item()) * x.size(0)
            preds = (torch.sigmoid(s_log) >= 0.5).float()
            tr_correct += int((preds == y_col).sum().item())
            tr_total += x.size(0)

        student.eval()
        val_loss_sum = 0.0
        val_correct = 0
        val_total = 0
        with torch.no_grad():
            for x, aux, y, t_log in val_loader:
                x = x.to(device)
                aux = aux.to(device)
                y_col = y.unsqueeze(1).to(device)
                t_col = t_log.unsqueeze(1).to(device)
                s_log = student(x, aux)
                v_loss = criterion(s_log, t_col, y_col)
                val_loss_sum += float(v_loss.item()) * x.size(0)
                preds = (torch.sigmoid(s_log) >= 0.5).float()
                val_correct += int((preds == y_col).sum().item())
                val_total += x.size(0)

        tr_loss = tr_loss_sum / max(1, tr_total)
        tr_acc = tr_correct / max(1, tr_total)
        val_loss = val_loss_sum / max(1, val_total)
        val_acc = val_correct / max(1, val_total)
        ep_sec = time.perf_counter() - ep_t0

        history.append(
            {
                "epoch": epoch,
                "train_loss": round(tr_loss, 5),
                "train_acc": round(tr_acc, 4),
                "val_loss": round(val_loss, 5),
                "val_acc": round(val_acc, 4),
                "epoch_sec": round(ep_sec, 2),
            }
        )
        print(
            f"  Epoch {epoch:02d}/{epochs:02d} | train_loss={tr_loss:.4f} acc={tr_acc*100:.2f}% | "
            f"val_loss={val_loss:.4f} acc={val_acc*100:.2f}% | {ep_sec:.1f}s"
        )

        if val_loss < best_val_loss:
            best_val_loss = val_loss
            best_epoch = epoch
            no_improve = 0
            torch.save(
                {
                    "variant": "student_distilled",
                    "model_kwargs": student_kwargs,
                    "model_state_dict": student.state_dict(),
                    "best_epoch": best_epoch,
                    "best_val_loss": round(best_val_loss, 5),
                    "best_val_acc": round(val_acc, 4),
                    "distillation_params": {
                        "temperature": temperature,
                        "alpha": alpha,
                        "pos_weight": round(pos_weight_val, 4),
                        "teacher_checkpoint": "trackphish_teacher_enhanced.pt",
                    },
                    "seed": SEED,
                },
                str(ckpt_path),
            )
        else:
            no_improve += 1
            if no_improve >= patience:
                print(f"  Early stopping at epoch {epoch} (best epoch={best_epoch}, val_loss={best_val_loss:.5f})")
                break

    total_distill_sec = round(time.perf_counter() - train_t0, 2)
    best_student = load_student_checkpoint(ckpt_path, device="cpu")
    summary = {
        "checkpoint": str(ckpt_path),
        "best_epoch": best_epoch,
        "best_val_loss": round(best_val_loss, 5),
        "training_duration_sec": total_distill_sec,
        "temperature": temperature,
        "alpha": alpha,
        "pos_weight": round(pos_weight_val, 4),
        "history": history,
    }
    return best_student, summary


def verify_onnx_pytorch_parity(
    student: StudentTrackPhishTorch,
    test_ds: TrackPhishDataset,
    mgr_fp32: DistillationManager,
    mgr_int8: DistillationManager,
    num_urls: int = 100,
) -> Dict:
    """Checks ONNX Runtime FP32 output parity (<1e-3) and INT8 deviation on 100 test URLs."""
    n = min(num_urls, len(test_ds))
    xs = []
    auxs = []
    for i in range(n):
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

    int8_logits, _ = mgr_int8.predict_batch(x_np, aux_np)
    int8_logits = int8_logits.reshape(-1)
    int8_probs = 1.0 / (1.0 + np.exp(-np.clip(int8_logits, -60.0, 60.0)))

    fp32_max_logit_diff = float(np.max(np.abs(pt_logits - fp32_logits)))
    fp32_max_prob_diff = float(np.max(np.abs(pt_probs - fp32_probs)))
    int8_max_logit_diff = float(np.max(np.abs(pt_logits - int8_logits)))
    int8_max_prob_diff = float(np.max(np.abs(pt_probs - int8_probs)))

    assert fp32_max_logit_diff < 1e-3, f"FP32 ONNX logit diff {fp32_max_logit_diff} >= 1e-3"
    assert fp32_max_prob_diff < 1e-3, f"FP32 ONNX prob diff {fp32_max_prob_diff} >= 1e-3"

    return {
        "num_urls_checked": n,
        "fp32_max_abs_logit_diff": round(fp32_max_logit_diff, 8),
        "fp32_max_abs_prob_diff": round(fp32_max_prob_diff, 8),
        "fp32_within_1e3": True,
        "int8_max_abs_logit_diff": round(int8_max_logit_diff, 6),
        "int8_max_abs_prob_diff": round(int8_max_prob_diff, 6),
    }


def benchmark_single_url_latency(fn: Callable[[], None], warmup_runs: int = 20, bench_runs: int = 200) -> Dict:
    for _ in range(warmup_runs):
        fn()
    lat_ms: List[float] = []
    for _ in range(bench_runs):
        t0 = time.perf_counter()
        fn()
        lat_ms.append((time.perf_counter() - t0) * 1000.0)
    arr = np.array(lat_ms, dtype=np.float64)
    return {
        "warmup_runs": warmup_runs,
        "bench_runs": bench_runs,
        "avg_ms": round(float(np.mean(arr)), 4),
        "p95_ms": round(float(np.percentile(arr, 95)), 4),
        "min_ms": round(float(np.min(arr)), 4),
        "max_ms": round(float(np.max(arr)), 4),
    }


def benchmark_end_to_end_pipeline(
    urls: List[str],
    teacher_model,
    student_pt: StudentTrackPhishTorch,
    mgr_fp32: DistillationManager,
    mgr_int8: DistillationManager,
    static_ext: Optional[StaticEmbeddingExtractor] = None,
    num_e2e_urls: int = 5,
) -> Dict:
    """
    Measures real CPU end-to-end single-URL latency components (without pre-extracted cache):
      1) URLSanitizer + HomoglyphGuard + FreeHostAnalyzer (offline) + LexicalEntropyAnalyzer
      2) StaticEmbeddingExtractor (Word2Vec + FastText + GloVe)
      3) ContextualTransformerExtractor (sequential DistilBERT + DistilRoBERTa + DistilGPT-2 + PCA)
      plus total end-to-end ms for each of the 4 models across `num_e2e_urls` test URLs after 1 warm-up.
    """
    sanitizer = URLSanitizer(max_sequence_length=DEFAULT_MODEL_CONFIG.max_sequence_length, remove_stopwords=True)
    hg_guard = HomoglyphGuard()
    fh_guard = FreeHostAnalyzer(enable_short_url_expansion=False)
    lex_guard = LexicalEntropyAnalyzer()
    static_ext = static_ext or StaticEmbeddingExtractor()
    trans_ext = ContextualTransformerExtractor(device="cpu", keep_models_loaded=False)

    sample_urls = urls[: min(num_e2e_urls + 1, len(urls))]
    prep_ms_list: List[float] = []
    static_ms_list: List[float] = []
    trans_ms_list: List[float] = []
    model_ms: Dict[str, List[float]] = {
        "teacher_pytorch": [],
        "student_pytorch": [],
        "student_onnx_fp32": [],
        "student_onnx_int8": [],
    }

    for i, url in enumerate(sample_urls):
        t0 = time.perf_counter()
        parsed = sanitizer.parse_url(url)
        tokens = sanitizer.get_token_strings(url, include_delimiters=False, pad=False)
        lex = lex_guard.analyze(url, parsed)
        hg = hg_guard.analyze(url)
        fh = fh_guard.analyze(url, parsed, allow_network_expansion=False)
        aux = np.array(
            [
                lex["lexical_risk_score"],
                hg["homoglyph_risk_score"],
                fh["free_hosting_risk_score"],
                1.0 if lex["is_brand_spoof"] else 0.0,
                1.0 if lex["is_ip_host"] else 0.0,
                float(lex["shannon_entropy"]["domain"]) / 8.0,
            ],
            dtype=np.float32,
        )
        t_prep = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        static_seq = static_ext.extract_static_sequence(tokens)
        t_static = (time.perf_counter() - t1) * 1000.0

        t2 = time.perf_counter()
        trans_seq = trans_ext.extract_contextual_sequence(tokens, raw_url=url)
        comb = np.concatenate([static_seq, trans_seq], axis=-1)
        t_trans = (time.perf_counter() - t2) * 1000.0

        x_t = torch.from_numpy(comb[np.newaxis, :, :])
        aux_t = torch.from_numpy(aux[np.newaxis, :])

        tm0 = time.perf_counter()
        with torch.no_grad():
            _ = teacher_model(x_t, aux_t)
        m_teacher = (time.perf_counter() - tm0) * 1000.0

        sm0 = time.perf_counter()
        with torch.no_grad():
            _ = student_pt(x_t, aux_t)
        m_student_pt = (time.perf_counter() - sm0) * 1000.0

        _, m_fp32 = mgr_fp32.predict_batch(comb[np.newaxis, :, :], aux[np.newaxis, :])
        _, m_int8 = mgr_int8.predict_batch(comb[np.newaxis, :, :], aux[np.newaxis, :])

        # Skip index 0 as warm-up
        if i > 0:
            prep_ms_list.append(t_prep)
            static_ms_list.append(t_static)
            trans_ms_list.append(t_trans)
            model_ms["teacher_pytorch"].append(m_teacher)
            model_ms["student_pytorch"].append(m_student_pt)
            model_ms["student_onnx_fp32"].append(m_fp32)
            model_ms["student_onnx_int8"].append(m_int8)

    gc.collect()
    base_fe = np.array(prep_ms_list) + np.array(static_ms_list) + np.array(trans_ms_list)
    e2e_summary: Dict[str, Dict] = {
        "n_e2e_urls_measured": len(prep_ms_list),
        "components_avg_ms": {
            "sanitization_and_guards": round(float(np.mean(prep_ms_list)), 2),
            "static_embeddings": round(float(np.mean(static_ms_list)), 2),
            "contextual_transformers_sequential": round(float(np.mean(trans_ms_list)), 2),
            "feature_pipeline_total": round(float(np.mean(base_fe)), 2),
        },
        "models_e2e_ms": {},
    }
    for key, m_list in model_ms.items():
        tot = base_fe + np.array(m_list)
        e2e_summary["models_e2e_ms"][key] = {
            "avg_ms": round(float(np.mean(tot)), 2),
            "p95_ms": round(float(np.percentile(tot, 95)), 2),
        }
    return e2e_summary


def evaluate_all_variants(
    teacher_model,
    student_pt: StudentTrackPhishTorch,
    mgr_fp32: DistillationManager,
    mgr_int8: DistillationManager,
    test_ds: TrackPhishDataset,
    batch_size: int = 64,
) -> Dict:
    loader = DataLoader(test_ds, batch_size=batch_size, shuffle=False, num_workers=0)
    t_probs, s_pt_probs, fp32_probs, int8_probs = [], [], [], []
    teacher_model.eval()
    student_pt.eval()

    with torch.no_grad():
        for x, aux, _ in loader:
            t_log, _ = teacher_model(x, aux)
            s_log = student_pt(x, aux)
            t_probs.append(torch.sigmoid(t_log).squeeze(-1).numpy())
            s_pt_probs.append(torch.sigmoid(s_log).squeeze(-1).numpy())

            x_np = x.numpy().astype(np.float32)
            aux_np = aux.numpy().astype(np.float32)
            f_log, _ = mgr_fp32.predict_batch(x_np, aux_np)
            q_log, _ = mgr_int8.predict_batch(x_np, aux_np)
            fp32_probs.append(1.0 / (1.0 + np.exp(-np.clip(f_log.reshape(-1), -60.0, 60.0))))
            int8_probs.append(1.0 / (1.0 + np.exp(-np.clip(q_log.reshape(-1), -60.0, 60.0))))

    y_true = test_ds.labels
    return {
        "teacher_pytorch": compute_classification_metrics(y_true, np.concatenate(t_probs), threshold=0.5),
        "student_pytorch": compute_classification_metrics(y_true, np.concatenate(s_pt_probs), threshold=0.5),
        "student_onnx_fp32": compute_classification_metrics(y_true, np.concatenate(fp32_probs), threshold=0.5),
        "student_onnx_int8": compute_classification_metrics(y_true, np.concatenate(int8_probs), threshold=0.5),
    }


def run_phase7_pipeline(
    epochs: int = 12,
    batch_size: int = 64,
    skip_train: bool = False,
) -> Dict:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    teacher_ckpt = CHECKPOINTS_DIR / "trackphish_teacher_enhanced.pt"
    student_ckpt = CHECKPOINTS_DIR / "trackphish_student.pt"

    if skip_train and student_ckpt.exists():
        student_pt = load_student_checkpoint(student_ckpt, device="cpu")
        distill_summary = {"checkpoint": str(student_ckpt), "note": "Loaded existing student checkpoint (--skip-train)"}
    else:
        student_pt, distill_summary = train_distilled_student(epochs=epochs, batch_size=batch_size)

    # Task 7.2 & 7.3: Export FP32 ONNX + Quantize INT8 ONNX
    print("\n--> Exporting FP32 ONNX and checking with onnx.checker...")
    mgr_export = DistillationManager(onnx_dir=ONNX_DIR, prefer_int8=False)
    fp32_path = mgr_export.export_student_to_onnx(student_pt)
    print(f"    Saved & verified FP32 ONNX -> {fp32_path} ({fp32_path.stat().st_size:,} bytes)")

    print("--> Dynamically quantizing to INT8 ONNX...")
    int8_path = mgr_export.quantize_student_to_int8()
    print(f"    Saved & verified INT8 ONNX -> {int8_path} ({int8_path.stat().st_size:,} bytes)")

    # Managers for separate FP32 vs strict INT8 inference
    mgr_fp32 = DistillationManager(onnx_dir=ONNX_DIR, prefer_int8=False, require_int8=False)
    mgr_int8 = DistillationManager(onnx_dir=ONNX_DIR, prefer_int8=True, require_int8=True)
    mgr_fp32.ensure_ready()
    mgr_int8.ensure_ready()

    test_ds = TrackPhishDataset("test", mode="enhanced")
    teacher_model = load_teacher_checkpoint(teacher_ckpt, device="cpu")

    # Task 7.4: 100-URL Parity Check
    print("\n--> Verifying ONNX Runtime vs PyTorch output parity on 100 test URLs...")
    parity = verify_onnx_pytorch_parity(student_pt, test_ds, mgr_fp32, mgr_int8, num_urls=100)
    print(
        f"    FP32 max diff: logit={parity['fp32_max_abs_logit_diff']:.2e}, prob={parity['fp32_max_abs_prob_diff']:.2e} (< 1e-3 PASS) | "
        f"INT8 max diff: logit={parity['int8_max_abs_logit_diff']:.4f}, prob={parity['int8_max_abs_prob_diff']:.4f}"
    )

    # Task 7.5a: Test-Split Accuracy / Precision / Recall / F1 / FPR / AUC
    print("\n--> Evaluating test-split (n=3,000) classification metrics across all 4 variants...")
    eval_metrics = evaluate_all_variants(teacher_model, student_pt, mgr_fp32, mgr_int8, test_ds, batch_size=batch_size)

    # Task 7.5b: 200-run Single-URL CPU Model-Only Latency Benchmark (after 20 warm-up runs)
    print("\n--> Benchmarking CPU single-URL model-only latency (20 warmup + 200 measured runs)...")
    x0, aux0, _ = test_ds[0]
    x0_pt = x0.unsqueeze(0).contiguous()
    aux0_pt = aux0.unsqueeze(0).contiguous()
    x0_np = x0_pt.numpy().astype(np.float32)
    aux0_np = aux0_pt.numpy().astype(np.float32)

    teacher_model.eval()
    student_pt.eval()
    lat_benchmarks = {
        "teacher_pytorch": benchmark_single_url_latency(
            lambda: teacher_model(x0_pt, aux0_pt), warmup_runs=20, bench_runs=200
        ),
        "student_pytorch": benchmark_single_url_latency(
            lambda: student_pt(x0_pt, aux0_pt), warmup_runs=20, bench_runs=200
        ),
        "student_onnx_fp32": benchmark_single_url_latency(
            lambda: mgr_fp32.predict_batch(x0_np, aux0_np), warmup_runs=20, bench_runs=200
        ),
        "student_onnx_int8": benchmark_single_url_latency(
            lambda: mgr_int8.predict_batch(x0_np, aux0_np), warmup_runs=20, bench_runs=200
        ),
    }

    # Task 7.5c: Load single-process E2E latency probe if present, else compute inline
    e2e_probe_path = REPORTS_DIR / "e2e_latency_probe.json"
    if e2e_probe_path.exists():
        print(f"--> Using measured end-to-end latency probe -> {e2e_probe_path}")
        e2e_summary = json.loads(e2e_probe_path.read_text(encoding="utf-8"))
    else:
        print("--> Measuring end-to-end single-URL CPU latency breakdown (1 warmup + 3 test URLs)...")
        e2e_urls = list(test_ds.urls[:4])
        del test_ds, trans_ext, x0, aux0, x0_pt, aux0_pt, x0_np, aux0_np
        gc.collect()
        e2e_summary = benchmark_end_to_end_pipeline(
            e2e_urls,
            teacher_model,
            student_pt,
            mgr_fp32,
            mgr_int8,
            static_ext=static_ext,
            num_e2e_urls=3,
        )
        e2e_probe_path.write_text(json.dumps(e2e_summary, indent=2), encoding="utf-8")

    artifact_paths = {
        "teacher_pytorch": teacher_ckpt,
        "student_pytorch": student_ckpt,
        "student_onnx_fp32": fp32_path,
        "student_onnx_int8": int8_path,
    }
    param_counts = {
        "teacher_pytorch": int(sum(p.numel() for p in teacher_model.parameters())),
        "student_pytorch": int(sum(p.numel() for p in student_pt.parameters())),
    }

    variants_report: Dict[str, Dict] = {}
    for key in ("teacher_pytorch", "student_pytorch", "student_onnx_fp32", "student_onnx_int8"):
        size_bytes = artifact_paths[key].stat().st_size
        variants_report[key] = {
            "artifact_path": str(artifact_paths[key].relative_to(ARTIFACTS_DIR.parent.parent)).replace("\\", "/"),
            "size_bytes": size_bytes,
            "size_mb": round(size_bytes / (1024 * 1024), 4),
            "param_count": param_counts.get(key, param_counts["student_pytorch"]),
            "model_only_latency": lat_benchmarks[key],
            "end_to_end_latency": e2e_summary["models_e2e_ms"][key],
            "test_metrics": eval_metrics[key],
        }
        m = eval_metrics[key]
        lb = lat_benchmarks[key]
        print(
            f"    [{key:18s}] size={variants_report[key]['size_mb']:.4f} MB | "
            f"model avg={lb['avg_ms']:.3f}ms p95={lb['p95_ms']:.3f}ms | "
            f"Acc={m['accuracy']*100:.2f}% F1={m['f1_score']*100:.2f}% AUC={m['roc_auc']:.4f}"
        )

    report = {
        "benchmark_date": time.strftime("%Y-%m-%d %H:%M:%S"),
        "seed": SEED,
        "distillation": distill_summary,
        "parity_check_100_urls": parity,
        "end_to_end_pipeline": e2e_summary,
        "variants": variants_report,
    }

    bench_path = REPORTS_DIR / "distillation_benchmark.json"
    bench_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nSaved distillation benchmark -> {bench_path}")

    # Update model_metadata.json with real student & ONNX metrics
    meta_path = CHECKPOINTS_DIR / "model_metadata.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["student_metrics"] = {
            "student_pytorch": eval_metrics["student_pytorch"],
            "student_onnx_fp32": eval_metrics["student_onnx_fp32"],
            "student_onnx_int8": eval_metrics["student_onnx_int8"],
            "parity_check_100_urls": parity,
            "sizes_mb": {k: variants_report[k]["size_mb"] for k in variants_report},
            "model_only_latency_ms": {
                k: {"avg": variants_report[k]["model_only_latency"]["avg_ms"], "p95": variants_report[k]["model_only_latency"]["p95_ms"]}
                for k in variants_report
            },
            "end_to_end_latency_ms": e2e_summary["models_e2e_ms"],
        }
        meta["student_note"] = "Phase 7 distilled student & INT8 ONNX evaluated on held-out test.csv (n=3,000, model-only)"
        meta["checkpoints"]["student_pytorch"] = "trackphish_student.pt"
        meta["checkpoints"]["student_onnx_fp32"] = "../onnx/trackphish_student.onnx"
        meta["checkpoints"]["student_onnx_int8"] = "../onnx/trackphish_student_int8.onnx"
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        print(f"Updated metadata -> {meta_path}")

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="TrackPhish Phase 7 Student Knowledge Distillation & ONNX Quantization")
    parser.add_argument("--epochs", type=int, default=12)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--skip-train", action="store_true")
    parser.add_argument("--e2e-worker", action="store_true")
    parser.add_argument("--e2e-count", type=int, default=5)
    args = parser.parse_args()

    if args.e2e_worker:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        test_urls, _ = load_urls_and_labels("test")
        teacher_model = load_teacher_checkpoint(CHECKPOINTS_DIR / "trackphish_teacher_enhanced.pt", device="cpu")
        student_pt = load_student_checkpoint(CHECKPOINTS_DIR / "trackphish_student.pt", device="cpu")
        mgr_fp32 = DistillationManager(onnx_dir=ONNX_DIR, prefer_int8=False, require_int8=False)
        mgr_int8 = DistillationManager(onnx_dir=ONNX_DIR, prefer_int8=True, require_int8=True)
        mgr_fp32.ensure_ready()
        mgr_int8.ensure_ready()
        summary = benchmark_end_to_end_pipeline(
            test_urls,
            teacher_model,
            student_pt,
            mgr_fp32,
            mgr_int8,
            num_e2e_urls=args.e2e_count,
        )
        probe_path = REPORTS_DIR / "e2e_latency_probe.json"
        probe_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"Saved E2E probe ({summary['n_e2e_urls_measured']} URLs) -> {probe_path}")
        return

    run_phase7_pipeline(epochs=args.epochs, batch_size=args.batch_size, skip_train=args.skip_train)


if __name__ == "__main__":
    main()
