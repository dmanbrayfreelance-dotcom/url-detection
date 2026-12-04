# TrackPhish Enhanced — Dataset Card

## 1. Source & Selection
- **Selected Option:** Option (c) — Stratified subset of a public academic benchmark dataset (chosen for CPU-only, 7.4 GB RAM hardware feasibility).
- **Source Dataset:** UCI Machine Learning Repository — **PhiUSIIL Phishing URL Dataset** (ID 967, Prasad & Chandra, 2024).
  - Download URL: `https://archive.ics.uci.edu/static/public/967/phiusiil+phishing+url+dataset.zip`
  - Label Convention Normalized: `1 = phishing` (raw PhiUSIIL `0`), `0 = legitimate` (raw PhiUSIIL `1`).
- **Demo-Only File:** `data/samples/sample_urls.csv` (32 URLs) is retained strictly for quick UI/API demos and is **never** included in training, validation, test, or reported evaluation metrics.

## 2. Cleaning & Deduplication Summary
| Metric | Count |
|---|---:|
| Raw rows read from PhiUSIIL CSV | 235,795 |
| Dropped invalid/malformed URLs | 8 |
| Dropped conflicting-label URLs | 2 |
| Dropped exact duplicate URLs | 425 |
| Dropped normalization-equivalent duplicates | 1,400 |
| **Total duplicates removed** | **1,825** |
| Cleaned unique pool | 233,960 |
| **Stratified subset selected (`seed=42`)** | **30,000** |

## 3. Split Distribution (Stratified 80 / 10 / 10, `seed=42`)
| Split | Total URLs | Legitimate (`0`) | Phishing (`1`) | Phishing % | File |
|---|---:|---:|---:|---:|---|
| Train (80%) | 24,000 | 16,716 | 7,284 | 30.35% | `data/processed/train.csv` |
| Validation (10%) | 3,000 | 2,090 | 910 | 30.33% | `data/processed/val.csv` |
| Test (10%) | 3,000 | 2,089 | 911 | 30.37% | `data/processed/test.csv` |
| **Total** | **30,000** | **20,895** | **9,105** | **30.35%** | — |

## 4. Leakage Verification
- `train_val_raw_overlap`: `0`
- `train_test_raw_overlap`: `0`
- `val_test_raw_overlap`: `0`
- `train_val_norm_overlap`: `0`
- `train_test_norm_overlap`: `0`
- `val_test_norm_overlap`: `0`
- **Total Cross-Split URL Overlap:** **0** (must be `0`).
- **Domain-Level Overlap (Hostnames without `www.`):** `train∩val=46`, `train∩test=43`, `val∩test=14`.

## 4B. Independent External Benchmark (`data/processed/external_benchmark.csv`)
- **Source:** HuggingFace `pirocheto/phishing-url` (`test.parquet`, Hannousse & Yahiouche 2021).
- **Cleaned Count:** `3,739` URLs (`1,883` legitimate / `1,856` phishing), `0` raw/normalized URL overlap with PhiUSIIL splits (`dropped_phiusiil_overlap=5`), `36` shared hostnames with `train.csv`.

## 5. Honest Comparison vs. Approved Abstract & IEEE TIFS 2025 Paper
| Aspect | IEEE Paper / Approved Abstract | TrackPhish Enhanced (This Project) |
|---|---|---|
| Total URLs | 121,966 (80/20 split) | 30,000 (80/10/10 split; stratified subset of 235,795-row PhiUSIIL) |
| Legitimate (`0`) | 84,955 (69.65%) | 20,895 (69.65%) |
| Phishing (`1`) | 37,011 (30.35%) | 9,105 (30.35%) |
| Sources | PhishTank + OpenPhish + Alexa + Common Crawl | UCI PhiUSIIL Phishing URL Dataset |
| Hardware Constraint | 16-core Xeon, 64 GB RAM | Intel Core CPU-only laptop, 7.4 GB RAM |

*Note: Our dataset uses a different public source and a 30,000-URL subset to fit laptop CPU/RAM limits, while preserving the paper's ~70/30 legitimate/phishing class ratio. Accuracy comparisons against the paper's 95.41% must always disclose this dataset difference.*
