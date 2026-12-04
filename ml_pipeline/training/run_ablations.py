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
from typing import Callable, Dict, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.optim as optim
from sklearn.metrics import average_precision_score
from torch.utils.data import DataLoader, TensorDataset

from ..config import ARTIFACTS_DIR, DEFAULT_MODEL_CONFIG, SEED
from ..embeddings.static_embeddings import StaticEmbeddingExtractor
from ..embeddings.transformer_embeddings import ContextualTransformerExtractor
from ..models.baselines import TrackPhishAblationCNN, URLSequenceLSTM, URLSequenceRNN
from ..preprocessing.url_sanitizer import URLSanitizer
from .evaluate import compute_classification_metrics
from .train import load_urls_and_labels

REPORTS_DIR = ARTIFACTS_DIR / "reports"


def build_cached_428d_tensors(split: str, mode: str = "paper") -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Builds [N, 128, 300] static + [N, 128, 128] cached transformer features in RAM."""
    urls, labels = load_urls_and_labels(split)
    sanitizer = URLSanitizer(max_sequence_length=DEFAULT_MODEL_CONFIG.max_sequence_length, remove_stopwords=(mode == "paper"))
    static_ext = StaticEmbeddingExtractor(mode=mode)
    trans_ext = ContextualTransformerExtractor()

    trans_arr = np.asarray(trans_ext.load_split_cache(split), dtype=np.float16).copy()
    n = len(urls)
    static_arr = np.zeros((n, 128, 300), dtype=np.float16)
    for i, u in enumerate(urls):
        toks = sanitizer.get_enhanced_token_strings(u) if mode == "enhanced" else sanitizer.get_token_strings(u)
        static_arr[i] = static_ext.extract_static_sequence(toks).astype(np.float16)
    return static_arr, trans_arr, labels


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
    tr_x: np.ndarray,
    tr_y: np.ndarray,
    va_x: np.ndarray,
    va_y: np.ndarray,
    te_x: np.ndarray,
    te_y: np.ndarray,
    ext_x: np.ndarray,
    ext_y: np.ndarray,
    epochs: int = 8,
    batch_size: int = 64,
    patience: int = 2,
) -> Dict:
    torch.manual_seed(SEED)
    model = model_fn()
    pos_w = torch.tensor([float((tr_y == 0).sum() / max(1, (tr_y == 1).sum()))], dtype=torch.float32)
    crit = nn.BCEWithLogitsLoss(pos_weight=pos_w)
    opt = optim.Adam(model.parameters(), lr=1e-3, weight_decay=1e-4)

    dl_tr = DataLoader(TensorDataset(torch.from_numpy(tr_x), torch.from_numpy(tr_y)), batch_size=batch_size, shuffle=True)
    dl_va = DataLoader(TensorDataset(torch.from_numpy(va_x), torch.from_numpy(va_y)), batch_size=batch_size, shuffle=False)

    best_loss = float("inf")
    best_state = None
    no_imp = 0
    t0 = time.perf_counter()

    for _ in range(epochs):
        model.train()
        for bx, by in dl_tr:
            opt.zero_grad()
            logits, _ = model(bx.float())
            loss = crit(logits, by.unsqueeze(1))
            loss.backward()
            opt.step()

        model.eval()
        v_sum = 0.0
        with torch.no_grad():
            for bx, by in dl_va:
                logits, _ = model(bx.float())
                v_sum += float(crit(logits, by.unsqueeze(1)).item()) * bx.size(0)
        v_loss = v_sum / len(va_y)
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

    def _predict(arr: np.ndarray) -> Tuple[np.ndarray, float]:
        probs = []
        t_inf0 = time.perf_counter()
        with torch.no_grad():
            for i in range(0, len(arr), batch_size):
                bx = torch.from_numpy(arr[i : i + batch_size]).float()
                logits, _ = model(bx)
                probs.append(torch.sigmoid(logits).squeeze(-1).numpy())
        avg_ms = ((time.perf_counter() - t_inf0) * 1000.0) / max(1, len(arr))
        return np.concatenate(probs), round(avg_ms, 4)

    te_probs, te_ms = _predict(te_x)
    ext_probs, _ = _predict(ext_x)

    return {
        "name": name,
        "params": sum(p.numel() for p in model.parameters()),
        "train_sec": train_sec,
        "batch_avg_ms_per_url": te_ms,
        "test_metrics": _eval_full_metrics(te_y, te_probs, threshold=0.5),
        "external_metrics": _eval_full_metrics(ext_y, ext_probs, threshold=0.5),
    }


def run_all_ablations(epochs: int = 8, batch_size: int = 64) -> Dict:
    tr_s, tr_t, tr_y = build_cached_428d_tensors("train")
    va_s, va_t, va_y = build_cached_428d_tensors("val")
    te_s, te_t, te_y = build_cached_428d_tensors("test")
    ex_s, ex_t, ex_y = build_cached_428d_tensors("external_benchmark")

    def cat428(s, t):
        return np.concatenate([s, np.asarray(t, dtype=np.float16)], axis=-1)

    tr_c = cat428(tr_s, tr_t)
    va_c = cat428(va_s, va_t)
    te_c = cat428(te_s, te_t)
    ex_c = cat428(ex_s, ex_t)

    experiments = [
        ("LSTM (428d)", lambda: URLSequenceLSTM(428), tr_c, va_c, te_c, ex_c),
        ("RNN (428d)", lambda: URLSequenceRNN(428), tr_c, va_c, te_c, ex_c),
        ("Traditional Embeddings (300d) + CNN", lambda: TrackPhishAblationCNN(300, False), tr_s, va_s, te_s, ex_s),
        ("Transformer Embeddings (128d) + CNN", lambda: TrackPhishAblationCNN(128, False), tr_t, va_t, te_t, ex_t),
        ("Combined (428d) + CNN (no attention)", lambda: TrackPhishAblationCNN(428, False), tr_c, va_c, te_c, ex_c),
        ("Combined (428d) + Fusion Attention + CNN", lambda: TrackPhishAblationCNN(428, True), tr_c, va_c, te_c, ex_c),
        ("Single: Word2Vec (100d) + CNN", lambda: TrackPhishAblationCNN(100, False), tr_s[:, :, 0:100], va_s[:, :, 0:100], te_s[:, :, 0:100], ex_s[:, :, 0:100]),
        ("Single: FastText (100d) + CNN", lambda: TrackPhishAblationCNN(100, False), tr_s[:, :, 100:200], va_s[:, :, 100:200], te_s[:, :, 100:200], ex_s[:, :, 100:200]),
        ("Single: GloVe (100d) + CNN", lambda: TrackPhishAblationCNN(100, False), tr_s[:, :, 200:300], va_s[:, :, 200:300], te_s[:, :, 200:300], ex_s[:, :, 200:300]),
        ("Single: BERT (43d) + CNN", lambda: TrackPhishAblationCNN(43, False), tr_t[:, :, 0:43], va_t[:, :, 0:43], te_t[:, :, 0:43], ex_t[:, :, 0:43]),
        ("Single: RoBERTa (43d) + CNN", lambda: TrackPhishAblationCNN(43, False), tr_t[:, :, 43:86], va_t[:, :, 43:86], te_t[:, :, 43:86], ex_t[:, :, 43:86]),
        ("Single: GPT-2 (42d) + CNN", lambda: TrackPhishAblationCNN(42, False), tr_t[:, :, 86:128], va_t[:, :, 86:128], te_t[:, :, 86:128], ex_t[:, :, 86:128]),
    ]

    results = {}
    for label, mfn, rx, vx, tx, ex in experiments:
        print(f"--> Running ablation: {label}")
        results[label] = train_and_eval_ablation(
            label, mfn, rx, tr_y, vx, va_y, tx, te_y, ex, ex_y, epochs=epochs, batch_size=batch_size
        )

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = REPORTS_DIR / "ablations.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=8)
    parser.add_argument("--batch-size", type=int, default=64)
    args = parser.parse_args()
    run_all_ablations(epochs=args.epochs, batch_size=args.batch_size)


if __name__ == "__main__":
    main()
