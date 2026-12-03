"""
Dataset Preparation Pipeline for TrackPhish Enhanced.

Loads raw phishing & legitimate URL datasets (default: UCI PhiUSIIL Phishing URL Dataset),
normalizes labels (1 = phishing, 0 = legitimate), strips whitespace, removes exact and
normalization-equivalent duplicates, drops invalid URLs, performs a stratified 80/10/10
train/val/test split with seed 42, verifies zero cross-split leakage, and writes:
  - data/processed/train.csv
  - data/processed/val.csv
  - data/processed/test.csv
  - data/DATASET_CARD.md
"""
import argparse
import csv
import io
import json
import urllib.parse
import zipfile
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import httpx
import numpy as np

from ..config import DATA_DIR

PHIUSIIL_URL = "https://archive.ics.uci.edu/static/public/967/phiusiil+phishing+url+dataset.zip"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
DATASET_CARD_PATH = DATA_DIR / "DATASET_CARD.md"
SEED = 42


def is_valid_url(url: str) -> bool:
    """Checks whether a URL string is syntactically usable for lexical inspection."""
    if not url or len(url) < 4 or len(url) > 2048:
        return False
    if any(ch.isspace() for ch in url):
        return False
    candidate = url if "://" in url else f"http://{url}"
    try:
        parsed = urllib.parse.urlsplit(candidate)
    except Exception:
        return False
    if parsed.scheme.lower() not in ("http", "https", "ftp"):
        return False
    host = parsed.hostname or ""
    if not host or "." not in host:
        return False
    return True


def normalize_url_key(url: str) -> str:
    """Canonical key used for duplicate detection after normalization."""
    cleaned = url.strip()
    candidate = cleaned if "://" in cleaned else f"http://{cleaned}"
    parsed = urllib.parse.urlsplit(candidate)
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    if netloc.endswith(":80") and scheme == "http":
        netloc = netloc[:-3]
    elif netloc.endswith(":443") and scheme == "https":
        netloc = netloc[:-4]
    path = parsed.path or ""
    if path == "/":
        path = ""
    elif len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{scheme}://{netloc}{path}{query}"


def download_phiusiil(raw_zip_path: Path) -> Path:
    """Downloads the UCI PhiUSIIL Phishing URL Dataset zip if not already cached."""
    raw_zip_path.parent.mkdir(parents=True, exist_ok=True)
    if raw_zip_path.exists() and raw_zip_path.stat().st_size > 1_000_000:
        print(f"Using cached dataset archive: {raw_zip_path} ({raw_zip_path.stat().st_size:,} bytes)")
        return raw_zip_path

    print(f"Downloading UCI PhiUSIIL dataset from {PHIUSIIL_URL} ...")
    with httpx.Client(follow_redirects=True, timeout=60.0) as client:
        resp = client.get(PHIUSIIL_URL)
        resp.raise_for_status()
        raw_zip_path.write_bytes(resp.content)
    print(f"Saved {raw_zip_path} ({raw_zip_path.stat().st_size:,} bytes)")
    return raw_zip_path


def load_phiusiil_rows(raw_zip_path: Path) -> Tuple[List[Dict], Dict[str, int]]:
    """
    Loads PhiUSIIL CSV and normalizes labels to:
      1 = phishing, 0 = legitimate.
    Note: In raw PhiUSIIL, label=1 denotes legitimate and label=0 denotes phishing,
    so labels are explicitly inverted here.
    """
    stats = Counter()
    cleaned_rows: List[Dict] = []
    seen_exact = set()
    seen_norm = set()

    with zipfile.ZipFile(raw_zip_path, "r") as zf:
        csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not csv_names:
            raise FileNotFoundError(f"No CSV file found inside {raw_zip_path}")
        with zf.open(csv_names[0], "r") as f:
            reader = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8", errors="ignore"))
            for row in reader:
                stats["raw_total"] += 1
                raw_url = (row.get("URL") or row.get("url") or "").strip()
                raw_lbl = str(row.get("label", "")).strip()

                if not is_valid_url(raw_url):
                    stats["dropped_invalid"] += 1
                    continue

                if raw_lbl == "0":
                    norm_label = 1  # PhiUSIIL 0 -> phishing (1)
                elif raw_lbl == "1":
                    norm_label = 0  # PhiUSIIL 1 -> legitimate (0)
                else:
                    stats["dropped_invalid_label"] += 1
                    continue

                if raw_url in seen_exact:
                    stats["dropped_exact_dup"] += 1
                    continue
                seen_exact.add(raw_url)

                norm_key = normalize_url_key(raw_url)
                if norm_key in seen_norm:
                    stats["dropped_norm_dup"] += 1
                    continue
                seen_norm.add(norm_key)

                cleaned_rows.append({
                    "url": raw_url,
                    "normalized_key": norm_key,
                    "label": norm_label,
                })

    stats["cleaned_total"] = len(cleaned_rows)
    return cleaned_rows, dict(stats)


def stratified_subset(
    rows: List[Dict],
    target_total: int = 30000,
    phish_ratio: float = 0.3035,
    seed: int = SEED,
) -> List[Dict]:
    """
    Draws a deterministic stratified subset preserving realistic class imbalance
    (default ~30.35% phishing / ~69.65% legitimate, matching the IEEE paper's 37,011 / 121,966 ratio).
    """
    rng = np.random.default_rng(seed)
    phish_rows = [r for r in rows if r["label"] == 1]
    legit_rows = [r for r in rows if r["label"] == 0]

    if target_total <= 0 or target_total >= len(rows):
        combined = list(rows)
        rng.shuffle(combined)
        return combined

    n_phish = min(len(phish_rows), int(round(target_total * phish_ratio)))
    n_legit = min(len(legit_rows), target_total - n_phish)

    phish_idx = rng.choice(len(phish_rows), size=n_phish, replace=False)
    legit_idx = rng.choice(len(legit_rows), size=n_legit, replace=False)

    subset = [phish_rows[i] for i in phish_idx] + [legit_rows[i] for i in legit_idx]
    rng.shuffle(subset)
    return subset


def split_80_10_10(
    rows: List[Dict], seed: int = SEED
) -> Tuple[List[Dict], List[Dict], List[Dict]]:
    """Performs deterministic stratified 80/10/10 train/val/test split with fixed seed."""
    rng = np.random.default_rng(seed)
    train_rows, val_rows, test_rows = [], [], []
    for cls in (0, 1):
        cls_rows = [r for r in rows if r["label"] == cls]
        idx = rng.permutation(len(cls_rows))
        n_total = len(cls_rows)
        n_train = int(round(0.80 * n_total))
        n_val = int(round(0.10 * n_total))
        train_rows.extend(cls_rows[i] for i in idx[:n_train])
        val_rows.extend(cls_rows[i] for i in idx[n_train : n_train + n_val])
        test_rows.extend(cls_rows[i] for i in idx[n_train + n_val :])
    rng.shuffle(train_rows)
    rng.shuffle(val_rows)
    rng.shuffle(test_rows)
    return train_rows, val_rows, test_rows


def check_leakage(
    train_rows: List[Dict], val_rows: List[Dict], test_rows: List[Dict]
) -> Dict[str, int]:
    """Verifies zero overlap across train/val/test splits for both raw URLs and normalized keys."""
    def keys(split):
        return ({r["url"] for r in split}, {r["normalized_key"] for r in split})

    tr_u, tr_k = keys(train_rows)
    va_u, va_k = keys(val_rows)
    te_u, te_k = keys(test_rows)

    return {
        "train_val_raw_overlap": len(tr_u & va_u),
        "train_test_raw_overlap": len(tr_u & te_u),
        "val_test_raw_overlap": len(va_u & te_u),
        "train_val_norm_overlap": len(tr_k & va_k),
        "train_test_norm_overlap": len(tr_k & te_k),
        "val_test_norm_overlap": len(va_k & te_k),
    }


def write_split_csv(path: Path, rows: List[Dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["url", "label"])
        writer.writeheader()
        for r in rows:
            writer.writerow({"url": r["url"], "label": r["label"]})


def write_dataset_card(
    card_path: Path,
    stats: Dict[str, int],
    train_rows: List[Dict],
    val_rows: List[Dict],
    test_rows: List[Dict],
    leakage: Dict[str, int],
    target_total: int,
) -> None:
    def split_counts(rows: List[Dict]) -> Tuple[int, int, int]:
        tot = len(rows)
        ph = sum(1 for r in rows if r["label"] == 1)
        lg = tot - ph
        return tot, lg, ph

    tr_t, tr_l, tr_p = split_counts(train_rows)
    va_t, va_l, va_p = split_counts(val_rows)
    te_t, te_l, te_p = split_counts(test_rows)
    all_t = tr_t + va_t + te_t
    all_l = tr_l + va_l + te_l
    all_p = tr_p + va_p + te_p
    dups_removed = stats.get("dropped_exact_dup", 0) + stats.get("dropped_norm_dup", 0)

    content = f"""# TrackPhish Enhanced — Dataset Card

## 1. Source & Selection
- **Selected Option:** Option (c) — Stratified subset of a public academic benchmark dataset (chosen for CPU-only, 7.4 GB RAM hardware feasibility).
- **Source Dataset:** UCI Machine Learning Repository — **PhiUSIIL Phishing URL Dataset** (ID 967, Prasad & Chandra, 2024).
  - Download URL: `{PHIUSIIL_URL}`
  - Label Convention Normalized: `1 = phishing` (raw PhiUSIIL `0`), `0 = legitimate` (raw PhiUSIIL `1`).
- **Demo-Only File:** `data/samples/sample_urls.csv` (32 URLs) is retained strictly for quick UI/API demos and is **never** included in training, validation, test, or reported evaluation metrics.

## 2. Cleaning & Deduplication Summary
| Metric | Count |
|---|---:|
| Raw rows read from PhiUSIIL CSV | {stats.get("raw_total", 0):,} |
| Dropped invalid/malformed URLs | {stats.get("dropped_invalid", 0):,} |
| Dropped exact duplicate URLs | {stats.get("dropped_exact_dup", 0):,} |
| Dropped normalization-equivalent duplicates | {stats.get("dropped_norm_dup", 0):,} |
| **Total duplicates removed** | **{dups_removed:,}** |
| Cleaned unique pool | {stats.get("cleaned_total", 0):,} |
| **Stratified subset selected (`seed={SEED}`)** | **{all_t:,}** |

## 3. Split Distribution (Stratified 80 / 10 / 10, `seed={SEED}`)
| Split | Total URLs | Legitimate (`0`) | Phishing (`1`) | Phishing % | File |
|---|---:|---:|---:|---:|---|
| Train (80%) | {tr_t:,} | {tr_l:,} | {tr_p:,} | {tr_p / tr_t * 100:.2f}% | `data/processed/train.csv` |
| Validation (10%) | {va_t:,} | {va_l:,} | {va_p:,} | {va_p / va_t * 100:.2f}% | `data/processed/val.csv` |
| Test (10%) | {te_t:,} | {te_l:,} | {te_p:,} | {te_p / te_t * 100:.2f}% | `data/processed/test.csv` |
| **Total** | **{all_t:,}** | **{all_l:,}** | **{all_p:,}** | **{all_p / all_t * 100:.2f}%** | — |

## 4. Leakage Verification
- `train_val_raw_overlap`: `{leakage["train_val_raw_overlap"]}`
- `train_test_raw_overlap`: `{leakage["train_test_raw_overlap"]}`
- `val_test_raw_overlap`: `{leakage["val_test_raw_overlap"]}`
- `train_val_norm_overlap`: `{leakage["train_val_norm_overlap"]}`
- `train_test_norm_overlap`: `{leakage["train_test_norm_overlap"]}`
- `val_test_norm_overlap`: `{leakage["val_test_norm_overlap"]}`
- **Total Cross-Split Overlap:** **{sum(leakage.values())}** (must be `0`).

## 5. Honest Comparison vs. Approved Abstract & IEEE TIFS 2025 Paper
| Aspect | IEEE Paper / Approved Abstract | TrackPhish Enhanced (This Project) |
|---|---|---|
| Total URLs | 121,966 (80/20 split) | {all_t:,} (80/10/10 split; stratified subset of 235,795-row PhiUSIIL) |
| Legitimate (`0`) | 84,955 (69.65%) | {all_l:,} ({all_l / all_t * 100:.2f}%) |
| Phishing (`1`) | 37,011 (30.35%) | {all_p:,} ({all_p / all_t * 100:.2f}%) |
| Sources | PhishTank + OpenPhish + Alexa + Common Crawl | UCI PhiUSIIL Phishing URL Dataset |
| Hardware Constraint | 16-core Xeon, 64 GB RAM | Intel Core CPU-only laptop, 7.4 GB RAM |

*Note: Our dataset uses a different public source and a {all_t:,}-URL subset to fit laptop CPU/RAM limits, while preserving the paper's ~70/30 legitimate/phishing class ratio. Accuracy comparisons against the paper's 95.41% must always disclose this dataset difference.*
"""
    card_path.write_text(content, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare stratified train/val/test URL datasets.")
    parser.add_argument("--target-total", type=int, default=30000, help="Total URLs in stratified subset (0 = full).")
    parser.add_argument("--seed", type=int, default=SEED, help="Random seed.")
    args = parser.parse_args()

    raw_zip = RAW_DIR / "phiusiil.zip"
    download_phiusiil(raw_zip)
    cleaned_rows, stats = load_phiusiil_rows(raw_zip)
    subset_rows = stratified_subset(cleaned_rows, target_total=args.target_total, seed=args.seed)
    train_rows, val_rows, test_rows = split_80_10_10(subset_rows, seed=args.seed)

    leakage = check_leakage(train_rows, val_rows, test_rows)
    if sum(leakage.values()) != 0:
        raise RuntimeError(f"Data leakage detected across splits: {leakage}")

    write_split_csv(PROCESSED_DIR / "train.csv", train_rows)
    write_split_csv(PROCESSED_DIR / "val.csv", val_rows)
    write_split_csv(PROCESSED_DIR / "test.csv", test_rows)
    write_dataset_card(DATASET_CARD_PATH, stats, train_rows, val_rows, test_rows, leakage, args.target_total)

    summary = {
        "stats": stats,
        "subset_total": len(subset_rows),
        "splits": {
            "train": len(train_rows),
            "val": len(val_rows),
            "test": len(test_rows),
        },
        "leakage": leakage,
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
