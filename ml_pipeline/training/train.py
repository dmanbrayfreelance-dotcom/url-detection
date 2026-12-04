"""
Real PyTorch Training Pipeline for TrackPhish Teacher Models.

Trains two variants strictly on `data/processed/train.csv` with early stopping on `val.csv`:
  1. `paper` variant (`aux_dim=0`): Multi-Embedding (428d) -> Fusion Attention -> Dual Conv1D -> GlobalMaxPool -> Dense(256, 128) -> Sigmoid
     -> saved to `ml_pipeline/artifacts/checkpoints/trackphish_teacher_paper.pt`
  2. `enhanced` variant (`aux_dim=6`): Adds the 6-dim auxiliary risk branch (lexical, homoglyph, free-host, brand spoof, IP host, domain entropy)
     -> saved to `ml_pipeline/artifacts/checkpoints/trackphish_teacher_enhanced.pt`

Training settings (reproducible, seed=42):
  - Loss: BCEWithLogitsLoss(pos_weight = n_neg / n_pos computed on train split)
  - Optimizer: Adam(lr=1e-3, weight_decay=1e-4)
  - Batch size: 64 (configurable 32-64)
  - Epochs: up to 10 (--epochs), with early stopping on validation loss (patience=3)
  - Logs per-epoch metrics to `ml_pipeline/artifacts/reports/training_history.json`
  - Plots `ml_pipeline/artifacts/reports/training_curves.png`
"""
import argparse
import csv
import json
import time
from pathlib import Path
from typing import Dict, List, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch
import torch.nn as nn
import torch.optim as optim
from torch.utils.data import DataLoader, Dataset

from ..config import ARTIFACTS_DIR, CHECKPOINTS_DIR, DATA_DIR, DEFAULT_MODEL_CONFIG
from ..embeddings.static_embeddings import StaticEmbeddingExtractor
from ..embeddings.transformer_embeddings import ContextualTransformerExtractor
from ..models.trackphish_1dcnn import TrackPhish1DCNN
from ..preprocessing.free_host_analyzer import FreeHostAnalyzer
from ..preprocessing.homoglyph_guard import HomoglyphGuard
from ..preprocessing.lexical_entropy import LexicalEntropyAnalyzer
from ..preprocessing.url_sanitizer import URLSanitizer

CACHE_DIR = ARTIFACTS_DIR / "cache"
REPORTS_DIR = ARTIFACTS_DIR / "reports"
PROCESSED_DIR = DATA_DIR / "processed"
SEED = 42


def set_seed(seed: int = SEED) -> None:
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def load_urls_and_labels(split: str) -> Tuple[List[str], np.ndarray]:
    urls: List[str] = []
    labels: List[int] = []
    with open(PROCESSED_DIR / f"{split}.csv", "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            urls.append(row["url"].strip())
            labels.append(int(row["label"]))
    return urls, np.array(labels, dtype=np.float32)


def precompute_or_load_aux_features(split: str, urls: List[str]) -> np.ndarray:
    """Computes or loads cached 6-dim auxiliary risk features [N, 6] for a split."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    aux_path = CACHE_DIR / f"aux_{split}.npy"
    if aux_path.exists():
        arr = np.load(aux_path)
        if arr.shape == (len(urls), 6):
            return arr.astype(np.float32)

    t0 = time.perf_counter()
    sanitizer = URLSanitizer(max_sequence_length=DEFAULT_MODEL_CONFIG.max_sequence_length, remove_stopwords=True)
    hg_guard = HomoglyphGuard()
    fh_guard = FreeHostAnalyzer()
    lex_guard = LexicalEntropyAnalyzer()

    aux = np.zeros((len(urls), 6), dtype=np.float32)
    for i, url in enumerate(urls):
        parsed = sanitizer.parse_url(url)
        lex = lex_guard.analyze(url, parsed)
        hg = hg_guard.analyze(url)
        fh = fh_guard.analyze(url, parsed)
        aux[i] = [
            float(lex["lexical_risk_score"]),
            float(hg["homoglyph_risk_score"]),
            float(fh["free_hosting_risk_score"]),
            1.0 if lex["is_brand_spoof"] else 0.0,
            1.0 if lex["is_ip_host"] else 0.0,
            float(lex["shannon_entropy"]["domain"]) / 8.0,
        ]
    np.save(aux_path, aux)
    print(f"Computed & cached aux_{split}.npy ({aux.shape}) in {time.perf_counter()-t0:.2f}s")
    return aux


class TrackPhishDataset(Dataset):
    """Memory-efficient Dataset combining real static embeddings + float16 transformer cache + aux features."""

    def __init__(
        self,
        split: str,
        static_ext: StaticEmbeddingExtractor,
        trans_ext: ContextualTransformerExtractor,
    ):
        self.urls, self.labels = load_urls_and_labels(split)
        self.sanitizer = URLSanitizer(
            max_sequence_length=DEFAULT_MODEL_CONFIG.max_sequence_length,
            remove_stopwords=True,
        )
        self.tokens_list = [
            self.sanitizer.get_token_strings(u, include_delimiters=False, pad=False)
            for u in self.urls
        ]
        self.static_ext = static_ext
        self.trans_mmap = trans_ext.load_split_cache(split)
        self.aux = precompute_or_load_aux_features(split, self.urls)

        assert len(self.urls) == len(self.trans_mmap) == len(self.aux)

    def __len__(self) -> int:
        return len(self.urls)

    def __getitem__(self, idx: int):
        static_seq = self.static_ext.extract_static_sequence(self.tokens_list[idx])  # [128, 300]
        trans_seq = np.asarray(self.trans_mmap[idx], dtype=np.float32)  # [128, 128]
        x = np.concatenate([static_seq, trans_seq], axis=-1)  # [128, 428]
        return (
            torch.from_numpy(x),
            torch.from_numpy(self.aux[idx]),
            torch.tensor(self.labels[idx], dtype=torch.float32),
        )


def evaluate_epoch(
    model: TrackPhish1DCNN,
    loader: DataLoader,
    criterion: nn.Module,
    use_aux: bool,
    device: torch.device,
) -> Tuple[float, float]:
    model.eval()
    total_loss = 0.0
    correct = 0
    total = 0
    with torch.no_grad():
        for x, aux, y in loader:
            x = x.to(device)
            y_col = y.unsqueeze(1).to(device)
            aux_in = aux.to(device) if use_aux else None
            logits, _ = model(x, aux_in)
            loss = criterion(logits, y_col)
            total_loss += float(loss.item()) * x.size(0)
            preds = (torch.sigmoid(logits) >= 0.5).float()
            correct += int((preds == y_col).sum().item())
            total += x.size(0)
    return total_loss / max(1, total), correct / max(1, total)


def train_variant(
    variant_name: str,
    use_aux: bool,
    train_loader: DataLoader,
    val_loader: DataLoader,
    pos_weight_val: float,
    epochs: int,
    lr: float,
    weight_decay: float,
    patience: int,
    checkpoint_path: Path,
    device: torch.device,
) -> Dict:
    set_seed(SEED)
    aux_dim = 6 if use_aux else 0
    model_kwargs = {
        "input_dim": DEFAULT_MODEL_CONFIG.total_embedding_dim,
        "cnn_filters_1": DEFAULT_MODEL_CONFIG.cnn_filters_1,
        "cnn_filters_2": DEFAULT_MODEL_CONFIG.cnn_filters_2,
        "kernel_size": DEFAULT_MODEL_CONFIG.kernel_size,
        "dense_dim_1": DEFAULT_MODEL_CONFIG.dense_dim_1,
        "dropout_rate": DEFAULT_MODEL_CONFIG.dropout_rate,
        "dense_dim_2": DEFAULT_MODEL_CONFIG.dense_dim_2,
        "aux_dim": aux_dim,
    }
    model = TrackPhish1DCNN(**model_kwargs).to(device)
    pos_weight = torch.tensor([pos_weight_val], dtype=torch.float32, device=device)
    criterion = nn.BCEWithLogitsLoss(pos_weight=pos_weight)
    optimizer = optim.Adam(model.parameters(), lr=lr, weight_decay=weight_decay)

    best_val_loss = float("inf")
    best_epoch = 0
    no_improve = 0
    history = []

    print(f"\n=== Training Variant '{variant_name}' (aux_dim={aux_dim}, pos_weight={pos_weight_val:.4f}, epochs={epochs}) ===")
    for epoch in range(1, epochs + 1):
        t0 = time.perf_counter()
        model.train()
        tr_loss_sum = 0.0
        tr_correct = 0
        tr_total = 0

        for x, aux, y in train_loader:
            x = x.to(device)
            y_col = y.unsqueeze(1).to(device)
            aux_in = aux.to(device) if use_aux else None

            optimizer.zero_grad()
            logits, _ = model(x, aux_in)
            loss = criterion(logits, y_col)
            loss.backward()
            optimizer.step()

            tr_loss_sum += float(loss.item()) * x.size(0)
            preds = (torch.sigmoid(logits) >= 0.5).float()
            tr_correct += int((preds == y_col).sum().item())
            tr_total += x.size(0)

        train_loss = tr_loss_sum / max(1, tr_total)
        train_acc = tr_correct / max(1, tr_total)
        val_loss, val_acc = evaluate_epoch(model, val_loader, criterion, use_aux, device)
        ep_time = round(time.perf_counter() - t0, 2)

        row = {
            "epoch": epoch,
            "train_loss": round(train_loss, 5),
            "train_acc": round(train_acc, 5),
            "val_loss": round(val_loss, 5),
            "val_acc": round(val_acc, 5),
            "epoch_sec": ep_time,
        }
        history.append(row)
        print(
            f"  [{variant_name}] Epoch {epoch:02d}/{epochs:02d} | "
            f"train_loss={train_loss:.4f} train_acc={train_acc*100:.2f}% | "
            f"val_loss={val_loss:.4f} val_acc={val_acc*100:.2f}% ({ep_time}s)"
        )

        if val_loss < best_val_loss - 1e-4:
            best_val_loss = val_loss
            best_epoch = epoch
            no_improve = 0
            checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
            torch.save(
                {
                    "variant": variant_name,
                    "epoch": epoch,
                    "val_loss": val_loss,
                    "val_acc": val_acc,
                    "pos_weight": pos_weight_val,
                    "seed": SEED,
                    "model_kwargs": model_kwargs,
                    "model_state_dict": model.state_dict(),
                },
                str(checkpoint_path),
            )
        else:
            no_improve += 1
            if no_improve >= patience:
                print(f"  [{variant_name}] Early stopping triggered at epoch {epoch} (best epoch {best_epoch}, val_loss={best_val_loss:.4f})")
                break

    size_bytes = checkpoint_path.stat().st_size
    print(f"  Saved best '{variant_name}' checkpoint (epoch {best_epoch}) -> {checkpoint_path} ({size_bytes:,} bytes)")
    return {
        "variant": variant_name,
        "aux_dim": aux_dim,
        "best_epoch": best_epoch,
        "best_val_loss": round(best_val_loss, 5),
        "checkpoint_path": str(checkpoint_path),
        "checkpoint_bytes": size_bytes,
        "epochs_completed": len(history),
        "history": history,
    }


def plot_training_curves(results: Dict[str, Dict], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))

    for name, res in results.items():
        hist = res["history"]
        ep = [h["epoch"] for h in hist]
        axes[0].plot(ep, [h["train_loss"] for h in hist], linestyle="--", marker="o", label=f"{name} train")
        axes[0].plot(ep, [h["val_loss"] for h in hist], linestyle="-", marker="s", label=f"{name} val")
        axes[1].plot(ep, [h["train_acc"] * 100 for h in hist], linestyle="--", marker="o", label=f"{name} train")
        axes[1].plot(ep, [h["val_acc"] * 100 for h in hist], linestyle="-", marker="s", label=f"{name} val")

    axes[0].set_title("Teacher Training & Validation Loss")
    axes[0].set_xlabel("Epoch")
    axes[0].set_ylabel("BCEWithLogits Loss")
    axes[0].grid(True, alpha=0.3)
    axes[0].legend()

    axes[1].set_title("Teacher Training & Validation Accuracy (%)")
    axes[1].set_xlabel("Epoch")
    axes[1].set_ylabel("Accuracy (%)")
    axes[1].grid(True, alpha=0.3)
    axes[1].legend()

    plt.tight_layout()
    plt.savefig(out_path, dpi=150)
    plt.close(fig)


def run_training_pipeline(epochs: int = 10, batch_size: int = 64, patience: int = 3) -> Dict:
    set_seed(SEED)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"=== TrackPhish Teacher Training (device={device}, epochs={epochs}, batch_size={batch_size}, seed={SEED}) ===")

    static_ext = StaticEmbeddingExtractor()
    trans_ext = ContextualTransformerExtractor(device=str(device))

    train_ds = TrackPhishDataset("train", static_ext, trans_ext)
    val_ds = TrackPhishDataset("val", static_ext, trans_ext)

    n_pos = int((train_ds.labels == 1).sum())
    n_neg = int((train_ds.labels == 0).sum())
    pos_weight_val = n_neg / max(1, n_pos)
    print(f"Train split: {len(train_ds):,} URLs (legit={n_neg:,}, phish={n_pos:,}, pos_weight={pos_weight_val:.4f})")
    print(f"Val split:   {len(val_ds):,} URLs")

    gen = torch.Generator().manual_seed(SEED)
    train_loader = DataLoader(train_ds, batch_size=batch_size, shuffle=True, generator=gen, num_workers=0)
    val_loader = DataLoader(val_ds, batch_size=batch_size, shuffle=False, num_workers=0)

    t_all0 = time.perf_counter()
    paper_res = train_variant(
        variant_name="paper",
        use_aux=False,
        train_loader=train_loader,
        val_loader=val_loader,
        pos_weight_val=pos_weight_val,
        epochs=epochs,
        lr=DEFAULT_MODEL_CONFIG.learning_rate,
        weight_decay=DEFAULT_MODEL_CONFIG.weight_decay,
        patience=patience,
        checkpoint_path=CHECKPOINTS_DIR / "trackphish_teacher_paper.pt",
        device=device,
    )
    enhanced_res = train_variant(
        variant_name="enhanced",
        use_aux=True,
        train_loader=train_loader,
        val_loader=val_loader,
        pos_weight_val=pos_weight_val,
        epochs=epochs,
        lr=DEFAULT_MODEL_CONFIG.learning_rate,
        weight_decay=DEFAULT_MODEL_CONFIG.weight_decay,
        patience=patience,
        checkpoint_path=CHECKPOINTS_DIR / "trackphish_teacher_enhanced.pt",
        device=device,
    )

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    history_payload = {
        "seed": SEED,
        "device": str(device),
        "batch_size": batch_size,
        "max_epochs": epochs,
        "early_stopping_patience": patience,
        "lr": DEFAULT_MODEL_CONFIG.learning_rate,
        "weight_decay": DEFAULT_MODEL_CONFIG.weight_decay,
        "pos_weight": round(pos_weight_val, 5),
        "total_training_sec": round(time.perf_counter() - t_all0, 2),
        "variants": {
            "paper": paper_res,
            "enhanced": enhanced_res,
        },
    }
    hist_path = REPORTS_DIR / "training_history.json"
    hist_path.write_text(json.dumps(history_payload, indent=2), encoding="utf-8")

    curves_path = REPORTS_DIR / "training_curves.png"
    plot_training_curves(history_payload["variants"], curves_path)
    print(f"\nSaved training history -> {hist_path}")
    print(f"Saved training curves  -> {curves_path}")
    return history_payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Train TrackPhish Paper and Enhanced Teacher Models.")
    parser.add_argument("--epochs", type=int, default=10, help="Maximum training epochs")
    parser.add_argument("--batch-size", type=int, default=64, help="Training batch size (32-64)")
    parser.add_argument("--patience", type=int, default=3, help="Early stopping patience on val_loss")
    args = parser.parse_args()

    run_training_pipeline(epochs=args.epochs, batch_size=args.batch_size, patience=args.patience)


if __name__ == "__main__":
    main()
