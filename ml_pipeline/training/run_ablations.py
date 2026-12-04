"""
Phase 5 Baseline & Ablation Suite on Cached Multi-Embedding Tensors.

Runs all required experiments consistently on `train.csv` / `val.csv` / `test.csv`
(and `external_benchmark.csv`) reusing cached embeddings:
  - LSTM (428d)
  - RNN (428d)
  - Traditional embeddings (300d) + CNN
  - Transformer embeddings (128d) + CNN
  - Combined embeddings (428d) + CNN (without fusion attention)
  - Combined embeddings (428d) + Fusion Attention + CNN
  - Single-embedding models: Word2Vec (100d), FastText (100d), GloVe (100d),
    BERT (43d), RoBERTa (43d), GPT-2 (42d)
"""
import argparse
import json
import time
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.optim as optim
from sklearn.metrics import average_precision_score
from torch.utils.data import DataLoader, Dataset

from ..config import ARTIFACTS_DIR, DEFAULT_MODEL_CONFIG, SEED
from ..models.baselines import TrackPhishAblationCNN, URLSequenceLSTM, URLSequenceRNN
from .evaluate import compute_classification_metrics
from .train import load_urls_and_labels, precompute_or_load_static_cache

CACHE_DIR = ARTIFACTS_DIR / "cache"
REPORTS_DIR = ARTIFACTS_DIR / "reports"


class MemmapFeatureDataset(Dataset):
    """Zero-copy memmap slice Dataset keeping peak RAM < 300 MB across all ablations."""

    def __init__(
        self,
        labels: np.ndarray,
        static_mmap: Optional[np.ndarray] = None,
        static_slice: Optional[Tuple[int, int]] = None,
        trans_mmap: Optional[np.ndarray] = None,
        trans_slice: Optional[Tuple[int, int]] = None,
    ):
        self.labels = labels.astype(np.float32)
        self.static_mmap = static_mmap
        self.static_slice = static_slice
        self.trans_mmap = trans_mmap
        self.trans_slice = trans_slice

    def __len__(self) -> int:
        return len(self.labels)

    def __getitem__(self, idx: int):
        parts = []
        if self.static_mmap is not None:
            s = self.static_mmap[idx]
            if self.static_slice is not None:
                s = s[:, self.static_slice[0] : self.static_slice[1]]
            parts.append(np.asarray(s, dtype=np.float32))
        if self.trans_mmap is not None:
            t = self.trans_mmap[idx]
            if self.trans_slice is not None:
                t = t[:, self.trans_slice[0] : self.trans_slice[1]]
            parts.append(np.asarray(t, dtype=np.float32))
        x = parts[0] if len(parts) == 1 else np.concatenate(parts, axis=-1)
        return torch.from_numpy(x.copy()), torch.tensor(self.labels[idx], dtype=torch.float32)


def load_split_mmaps(split: str, mode: str = "paper") -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Ensures static_{mode}_{split}.npy exists and returns (static_mmap, trans_mmap, labels)."""
    _, labels = load_urls_and_labels(split)
    static_mmap = precompute_or_load_static_cache(split, mode=mode)
    prefix = "trans" if mode == "paper" else "trans_enh"
    trans_mmap = np.load(CACHE_DIR / f"{prefix}_{split}.npy", mmap_mode="r")
    return static_mmap, trans_mmap, labels


def _eval_full_metrics(y_true: np.ndarray, probs: np.ndarray, threshold: float = 0.5) -> Dict:
    m = compute_classification_metrics(y_true, probs, threshold=threshold)
    cm = m["confusion_matrix"]
    fnr = cm["fn"] / max(1, cm["fn"] + cm["tp"])
    m["false_negative_rate"] = round(fnr, 4)
    m["pr_auc"] = round(float(average_precision_score(y_true.astype(int), probs)), 4)
    return m


def train_and_eval_ablation(
    name: str,
    model_fn: Callable[[], nn.Module],
    tr_ds: Dataset,
    va_ds: Dataset,
    te_ds: Dataset,
    ext_ds: Dataset,
    epochs: int = 8,
    batch_size: int = 64,
    patience: int = 2,
) -> Dict:
    torch.manual_seed(SEED)
    model = model_fn()
    tr_y = tr_ds.labels
    pos_w = torch.tensor([float((tr_y == 0).sum() / max(1, (tr_y == 1).sum()))], dtype=torch.float32)
    crit = nn.BCEWithLogitsLoss(pos_weight=pos_w)
    opt = optim.Adam(model.parameters(), lr=1e-3, weight_decay=1e-4)

    gen = torch.Generator().manual_seed(SEED)
    dl_tr = DataLoader(tr_ds, batch_size=batch_size, shuffle=True, generator=gen, num_workers=0)
    dl_va = DataLoader(va_ds, batch_size=batch_size, shuffle=False, num_workers=0)

    best_loss = float("inf")
    best_state = None
    no_imp = 0
    t0 = time.perf_counter()

    for _ in range(epochs):
        model.train()
        for bx, by in dl_tr:
            opt.zero_grad()
            logits, _ = model(bx)
            loss = crit(logits, by.unsqueeze(1))
            loss.backward()
            opt.step()

        model.eval()
        v_sum = 0.0
        with torch.no_grad():
            for bx, by in dl_va:
                logits, _ = model(bx)
                v_sum += float(crit(logits, by.unsqueeze(1)).item()) * bx.size(0)
        v_loss = v_sum / max(1, len(va_ds))
        if v_loss < best_loss - 1e-4:
            best_loss = v_loss
            best_state = {k: v.cpu().clone() for k, v in model.state_dict().items()}
            no_imp = 0
        else:
            no_imp += 1
            if no_imp >= patience:
                break

    train_sec = round(time.perf_counter() - t0, 2)
    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()

    def _predict(ds: Dataset) -> Tuple[np.ndarray, float]:
        dl = DataLoader(ds, batch_size=batch_size, shuffle=False, num_workers=0)
        probs = []
        t_inf0 = time.perf_counter()
        with torch.no_grad():
            for bx, _ in dl:
                logits, _ = model(bx)
                probs.append(torch.sigmoid(logits).squeeze(-1).numpy())
        avg_ms = ((time.perf_counter() - t_inf0) * 1000.0) / max(1, len(ds))
        return np.concatenate(probs), round(avg_ms, 4)

    te_probs, te_ms = _predict(te_ds)
    ext_probs, _ = _predict(ext_ds)

    return {
        "name": name,
        "params": sum(p.numel() for p in model.parameters()),
        "train_sec": train_sec,
        "batch_avg_ms_per_url": te_ms,
        "test_metrics": _eval_full_metrics(te_ds.labels, te_probs, threshold=0.5),
        "external_metrics": _eval_full_metrics(ext_ds.labels, ext_probs, threshold=0.5),
    }


def run_all_ablations(epochs: int = 6, batch_size: int = 64) -> Dict:
    tr_s, tr_t, tr_y = load_split_mmaps("train", "paper")
    va_s, va_t, va_y = load_split_mmaps("val", "paper")
    te_s, te_t, te_y = load_split_mmaps("test", "paper")
    ex_s, ex_t, ex_y = load_split_mmaps("external_benchmark", "paper")

    etr_s, etr_t, _ = load_split_mmaps("train", "enhanced")
    eva_s, eva_t, _ = load_split_mmaps("val", "enhanced")
    ete_s, ete_t, _ = load_split_mmaps("test", "enhanced")
    eex_s, eex_t, _ = load_split_mmaps("external_benchmark", "enhanced")

    def make_ds(use_s: bool, s_slice, use_t: bool, t_slice, enhanced: bool = False):
        if enhanced:
            return (
                MemmapFeatureDataset(tr_y, etr_s if use_s else None, s_slice, etr_t if use_t else None, t_slice),
                MemmapFeatureDataset(va_y, eva_s if use_s else None, s_slice, eva_t if use_t else None, t_slice),
                MemmapFeatureDataset(te_y, ete_s if use_s else None, s_slice, ete_t if use_t else None, t_slice),
                MemmapFeatureDataset(ex_y, eex_s if use_s else None, s_slice, eex_t if use_t else None, t_slice),
            )
        return (
            MemmapFeatureDataset(tr_y, tr_s if use_s else None, s_slice, tr_t if use_t else None, t_slice),
            MemmapFeatureDataset(va_y, va_s if use_s else None, s_slice, va_t if use_t else None, t_slice),
            MemmapFeatureDataset(te_y, te_s if use_s else None, s_slice, te_t if use_t else None, t_slice),
            MemmapFeatureDataset(ex_y, ex_s if use_s else None, s_slice, ex_t if use_t else None, t_slice),
        )

    experiments = [
        ("LSTM (428d)", lambda: URLSequenceLSTM(428), make_ds(True, None, True, None)),
        ("RNN (428d)", lambda: URLSequenceRNN(428), make_ds(True, None, True, None)),
        ("Traditional Embeddings (300d) + CNN", lambda: TrackPhishAblationCNN(300, False), make_ds(True, None, False, None)),
        ("Transformer Embeddings (128d) + CNN", lambda: TrackPhishAblationCNN(128, False), make_ds(False, None, True, None)),
        ("Combined (428d) + CNN (no attention)", lambda: TrackPhishAblationCNN(428, False), make_ds(True, None, True, None)),
        ("Single: Word2Vec (100d) + CNN", lambda: TrackPhishAblationCNN(100, False), make_ds(True, (0, 100), False, None)),
        ("Single: FastText (100d) + CNN", lambda: TrackPhishAblationCNN(100, False), make_ds(True, (100, 200), False, None)),
        ("Single: GloVe (100d) + CNN", lambda: TrackPhishAblationCNN(100, False), make_ds(True, (200, 300), False, None)),
        ("Single: BERT (43d) + CNN", lambda: TrackPhishAblationCNN(43, False), make_ds(False, None, True, (0, 43))),
        ("Single: RoBERTa (43d) + CNN", lambda: TrackPhishAblationCNN(43, False), make_ds(False, None, True, (43, 86))),
        ("Single: GPT-2 (42d) + CNN", lambda: TrackPhishAblationCNN(42, False), make_ds(False, None, True, (86, 128))),
        ("Single: XLM-RoBERTa (44d) + CNN", lambda: TrackPhishAblationCNN(44, False), make_ds(False, None, True, (132, 176), enhanced=True)),
    ]

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = REPORTS_DIR / "ablations.json"
    results = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}

    # Reuse already-trained Paper & Enhanced Teachers (no redundant retraining)
    from ..config import CHECKPOINTS_DIR
    from ..models.trackphish_1dcnn import load_teacher_checkpoint
    from .train import TrackPhishDataset

    def _eval_ckpt(label: str, ckpt_file: str, mode: str, use_aux: bool) -> Dict:
        ckpt_p = CHECKPOINTS_DIR / ckpt_file
        mdl = load_teacher_checkpoint(ckpt_p, device="cpu")
        mdl.eval()
        def _run_sp(sp: str):
            ds = TrackPhishDataset(sp, mode=mode)
            dl = DataLoader(ds, batch_size=batch_size, shuffle=False, num_workers=0)
            ps = []
            t_inf0 = time.perf_counter()
            with torch.no_grad():
                for bx, baux, _ in dl:
                    lg, _ = mdl(bx, baux if use_aux else None)
                    ps.append(torch.sigmoid(lg).squeeze(-1).numpy())
            ms = ((time.perf_counter() - t_inf0) * 1000.0) / max(1, len(ds))
            return np.concatenate(ps), ds.labels, round(ms, 4)
        tp, ty, tms = _run_sp("test")
        ep, ey, _ = _run_sp("external_benchmark")
        return {
            "name": label,
            "params": sum(p.numel() for p in mdl.parameters()),
            "train_sec": 0.0,
            "reused_checkpoint": ckpt_file,
            "batch_avg_ms_per_url": tms,
            "test_metrics": _eval_full_metrics(ty, tp, threshold=0.5),
            "external_metrics": _eval_full_metrics(ey, ep, threshold=0.5),
        }

    for lbl, ckpt, md, aux_flag in (
        ("Combined (428d) + Fusion Attention + CNN", "trackphish_teacher_paper.pt", "paper", False),
        ("Enhanced (476d) + Fusion Attention + CNN (aux=6)", "trackphish_teacher_enhanced.pt", "enhanced", True),
    ):
        if lbl not in results:
            print(f"--> Evaluating trained checkpoint for: {lbl}")
            results[lbl] = _eval_ckpt(lbl, ckpt, md, aux_flag)
            out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")

    for label, mfn, (ds_tr, ds_va, ds_te, ds_ex) in experiments:
        if label in results:
            print(f"--> Skipping completed ablation: {label}")
            continue
        print(f"--> Running ablation: {label}", flush=True)
        results[label] = train_and_eval_ablation(
            label, mfn, ds_tr, ds_va, ds_te, ds_ex, epochs=epochs, batch_size=batch_size
        )
        out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
        tm = results[label]["test_metrics"]
        em = results[label]["external_metrics"]
        print(f"    test_acc={tm['accuracy']*100:.2f}% test_f1={tm['f1_score']*100:.2f}% | ext_acc={em['accuracy']*100:.2f}% ext_f1={em['f1_score']*100:.2f}%", flush=True)

    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--batch-size", type=int, default=128)
    args = parser.parse_args()
    run_all_ablations(epochs=args.epochs, batch_size=args.batch_size)


if __name__ == "__main__":
    main()
