# TrackPhish Enhanced: Zero-Visit Phishing URL Detection System

[![IEEE TIFS 2025](https://img.shields.io/badge/Base%20Paper-IEEE%20TIFS%202025-blue.svg)](https://ieeexplore.ieee.org/document/11220366)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.12](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.109%2B-009688.svg)](https://fastapi.tiangolo.com)
[![React](https://img.shields.io/badge/React-18.2%2B-61dafb.svg)](https://react.dev)
[![ONNX Runtime](https://img.shields.io/badge/ONNX-INT8%20Quantized-005ced.svg)](https://onnxruntime.ai)

An end-to-end **Zero-Live-Visit** phishing URL detection platform inspired by the IEEE Transactions on Information Forensics and Security (TIFS) 2025 paper:

> **"TrackPhish: A Multi-Embedding Attention-Enhanced 1D CNN Model for Phishing URL Detection"**  
> *Cheemaladinne Kondaiah, Alwyn Roshan Pais, and Routhu Srinivasa Rao (IEEE TIFS, Vol. 20, pp. 12188–12198, 2025)*  
> *DOI: `10.1109/TIFS.2025.3629558`*

TrackPhish Enhanced implements a reproducible PyTorch Multi-Embedding Attention 1D CNN Teacher alongside four practical engineering extensions: (1) a 6-dimensional auxiliary URL security branch + deterministic rule guards (`HomoglyphGuard`, `FreeHostAnalyzer`, `LexicalEntropyAnalyzer`), (2) Knowledge Distillation + `QUInt8` INT8 ONNX model compression (`0.0902 MB`), (3) separated Attention vs. Rule Overlay explainability + Dual Plain-English/RFC forensics, and (4) a FastAPI backend, React SOC dashboard, MongoDB Atlas persistence with graceful in-memory fallback and PII query redaction, and a least-privilege Manifest V3 Chrome Extension.

---

## System Architecture

```mermaid
flowchart TD
    subgraph ZeroVisit["1. Zero-Live-Visit Ingestion & Validation"]
        RawURL["Raw URL (<= 2048 chars, http/https)"] --> Val["Input Validator"]
        Val --> Sanitizer["URLSanitizer (Host, Path, Query Decomposition & Stopword Filtering)"]
    end

    subgraph Guards["2. Auxiliary Risk Features & Security Guards"]
        Sanitizer --> HG["HomoglyphGuard (Punycode xn--, Mixed Scripts, Confusables)"]
        Sanitizer --> FH["FreeHostAnalyzer (30 Free Hosts, 17 Shorteners, SSRF-Safe HEAD Expand)"]
        Sanitizer --> Lex["LexicalEntropyAnalyzer (Shannon Entropy, Raw IP, '@' Trick, Brand Spoof)"]
        HG & FH & Lex --> Aux6["6-Dim Auxiliary Risk Vector"]
    end

    subgraph Embeddings["3. 428-Dim Multi-Embedding Space"]
        Sanitizer --> W2V["Word2Vec (100d, train-only)"]
        Sanitizer --> FT["FastText (100d, subwords 3-6, train-only)"]
        Sanitizer --> GLV["GloVe (100d, train-only)"]
        Sanitizer --> TRF["Frozen DistilBERT (43d) + DistilRoBERTa (43d) + DistilGPT-2 (42d) via Train-Only PCA"]
        W2V & FT & GLV & TRF --> Concat["Combined Sequence Tensor [128, 428]"]
    end

    subgraph Classifier["4. Neural Models & Unified Decision"]
        Concat --> Fusion["Scaled Dot-Product Fusion Attention (4 heads, 128d) -> Attention Weights"]
        Fusion --> Teacher["Enhanced Teacher: Dual Conv1D(128, k=3) -> GlobalMaxPool -> Dense(256, 128) + Aux(6)"]
        Teacher -->|"Knowledge Distillation (T=3.0, alpha=0.6)"| Student["Distilled Student (88.6k params) -> INT8 ONNX (0.0902 MB)"]
        Teacher & Student & Aux6 --> Decision["make_url_decision() -> Model Prob or Guard Override"]
        Fusion -.->|"Raw Attention Only"| Heatmap["Token Attention Heatmap"]
        HG & FH & Lex -.->|"Separate Guard Overlay"| Heatmap
    end

    subgraph App["5. Serving, Privacy Persistence & UI"]
        Decision & Heatmap --> FastAPI["FastAPI Backend (Warmup at Startup via Lifespan)"]
        FastAPI -->|"SHA-256 Query Redaction"| Mongo[("MongoDB Atlas / Visible In-Memory Fallback")]
        FastAPI --> WebUI["React + Vite SOC Dashboard"]
        FastAPI --> Ext["MV3 Chrome Extension (activeTab + storage + explicit hosts)"]
    end
```

---

## Real Dataset (UCI PhiUSIIL 30,000-URL Stratified Subset)

Full split statistics and cleaning counts are documented in [`data/DATASET_CARD.md`](data/DATASET_CARD.md).

- **Source:** UCI Machine Learning Repository — *PhiUSIIL Phishing URL Dataset* (ID 967, 235,795 raw URLs; `1,826` exact/normalized duplicates and `8` malformed rows removed).
- **Stratified Splits (`seed=42`, `0` cross-split overlap):**
  - `train.csv`: `24,000` URLs (`16,716` legitimate / `7,284` phishing — `30.35%`)
  - `val.csv`: `3,000` URLs (`2,090` legitimate / `910` phishing — `30.33%`)
  - `test.csv`: `3,000` URLs (`2,089` legitimate / `911` phishing — `30.37%`)
- **Dataset Scope Difference vs. Base Paper:** Due to CPU/RAM laptop constraints (`7.4 GB` RAM), this project uses a `30,000`-URL stratified subset of UCI PhiUSIIL, whereas the IEEE paper reported results on `121,966` URLs (`80/20` split) from PhishTank, OpenPhish, Alexa, and Common Crawl.

---

## Measured Experimental Results (Held-Out `test.csv`, `n = 3,000`)

Full confusion matrices, Phase 6 guard diagnostics, and Phase 7 latency/parity tables are in [`RESULTS.md`](RESULTS.md).

| Model / Source | Dataset & Split | Accuracy | Precision | Recall | F1-Score | FPR | Model-Only Avg Latency |
|---|---|---:|---:|---:|---:|---:|---:|
| **IEEE Paper (Reported)** — TrackPhish | 121,966 URLs (80/20, external sources) | 95.41% *(98.55% on D1)* | — | 94.88% | 93.10% | 1.44% | — *(550 ms E2E reported)* |
| **Ours (Measured)** — Baseline: TF-IDF Char N-grams (3–5) + LR | PhiUSIIL subset (`test.csv`, `n=3,000`) | **99.77%** | **100.00%** | **99.23%** | **99.61%** | **0.00%** | — |
| **Ours (Measured)** — TrackPhish Paper Teacher (`aux_dim=0`) | PhiUSIIL subset (`test.csv`, `n=3,000`) | 89.63% | 89.37% | 74.75% | 81.41% | 3.88% | — |
| **Ours (Measured)** — TrackPhish Enhanced Teacher (`aux_dim=6`, model-only) | PhiUSIIL subset (`test.csv`, `n=3,000`) | 89.97% | 90.45% | 74.86% | 81.92% | 3.45% | `14.587 ms` (`1.9173 MB`) |
| **Ours (Measured)** — TrackPhish Enhanced + Rule Guards (`make_url_decision`) | PhiUSIIL subset (`test.csv`, `n=3,000`) | 89.97% | 90.24% | 75.08% | 81.97% | 3.54% | — |
| **Ours (Measured)** — Distilled Student (ONNX FP32, model-only) | PhiUSIIL subset (`test.csv`, `n=3,000`) | **90.53%** | 91.52% | **75.85%** | **82.95%** | 3.06% | **`2.401 ms`** (`0.3396 MB`) |
| **Ours (Measured)** — Distilled Student (ONNX INT8, model-only) | PhiUSIIL subset (`test.csv`, `n=3,000`) | 90.43% | **91.94%** | 75.08% | 82.66% | **2.87%** | `4.005 ms` (`0.0902 MB`) |

> **Comparability Note:** Reported IEEE paper metrics (`95.41%` / `98.55%` Acc, `94.88%` Recall, `93.10%` F1, `1.44%` FPR) are evaluated on a different `121,966`-URL dataset and server class; they are strictly shown as reference context alongside our measured `n=3,000` `test.csv` evaluations. See [`RESULTS.md`](RESULTS.md) for why stopword/delimiter stripping explains the gap between the neural model (`89.97%`–`90.53%`) and full-string TF-IDF char n-grams (`99.77%`), and why frozen transformer extraction makes uncached E2E CPU runtime `~3.6 s` while neural classifier forward latency is `2.40–4.01 ms`.

---

## Setup & Execution Commands

### 1. Environment Setup

> **Windows Smart App Control Note:** [`requirements.txt`](requirements.txt) pins `scipy>=1.11.0,<1.18.0` and [`requirements-train.txt`](requirements-train.txt) pins `torch>=2.1.0,<2.11.0` (verified with `scipy==1.16.3`/`1.17.1` and `torch==2.10.0+cpu`) to prevent Windows Application Control from blocking newly published un-reputed `.pyd`/`.dll` binaries without weakening host security protections.

```powershell
# 1. Create and activate Python virtual environment
python -m venv venv
.\venv\Scripts\activate          # Linux/macOS: source venv/bin/activate

# 2. Install backend runtime dependencies
pip install -r requirements.txt

# 3. Install ML training, embedding extraction & evaluation dependencies (optional for inference-only runtime)
pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements-train.txt

# 4. Install frontend dependencies & build production UI bundle
npm --prefix frontend install
npm --prefix frontend run build
```

### 2. Reproducible ML Pipeline Commands

Run these commands from the repository root with the virtual environment activated. See [`ml_pipeline/artifacts/README.md`](ml_pipeline/artifacts/README.md) for exact inputs/outputs of each artifact.

```bash
# Step 1: Prepare stratified train/val/test splits (30,000 URLs from UCI PhiUSIIL)
python -m ml_pipeline.data.prepare_dataset --target-total 30000 --seed 42

# Step 2: Build training-only URL token vocabulary (vocab.json)
python -m ml_pipeline.preprocessing.build_vocab

# Step 3: Train static embeddings on train.csv (Word2Vec, FastText, GloVe)
python -m ml_pipeline.embeddings.train_static

# Step 4: Extract contextual transformer embeddings & training-only PCA
# Recommended on GPU (used for current caches): open and run colab_extract_transformers.ipynb
# Or run locally / benchmark N URLs on CPU:
python -m ml_pipeline.embeddings.extract_transformers --benchmark 200

# Step 5: Train Paper (aux_dim=0) & Enhanced (aux_dim=6) Teacher models
python -m ml_pipeline.training.train --epochs 10 --batch-size 64 --patience 3

# Step 6: Evaluate models + TF-IDF baseline on held-out test.csv (writes metrics.json & plots)
python -m ml_pipeline.training.evaluate --batch-size 64

# Step 7: Distill compact student, export ONNX FP32/INT8, verify parity & benchmark latency
python -m ml_pipeline.training.distill --epochs 12 --batch-size 64
```

### 3. Running Backend, Frontend & Tests

```bash
# Start FastAPI backend (warms Teacher & INT8 ONNX Student once at startup via lifespan)
uvicorn backend.main:app --host 127.0.0.1 --port 8000

# Start Vite development server (in a separate terminal; auto-connects to 127.0.0.1:8000 locally)
cd frontend && npm run dev

# Or run full test suite across all 9 suites (unit, ML parity, guards, API integration)
pytest -v
```

- **Backend API & Docs:** `http://127.0.0.1:8000` (`/health`, `/docs`, `/redoc`)
- **Frontend UI:** `http://localhost:5173` (Vite dev) or `http://127.0.0.1:8000/` (after `npm --prefix frontend run build`)

### 4. Loading the Chrome Extension (Manifest V3)

1. Open Google Chrome and navigate to `chrome://extensions/`.
2. Enable **Developer mode** (top right).
3. Click **Load unpacked** and select the `chrome_extension` folder.
4. Select `Local (127.0.0.1:8000)` or `Cloud (Render)` and `Teacher Attention` or `ONNX INT8 Student` inside the popup, then click **Use Current Tab** / **Scan URL**.
5. If the selected backend is unreachable, the popup displays **`Backend unreachable — cannot scan`** rather than fabricating local heuristic predictions. Permissions are limited to `activeTab`, `storage`, and explicit localhost / Render hosts (no `<all_urls>` or global content scripts).

---

## REST API & Privacy Behavior

- **Query-String Privacy Redaction:** Before persisting URLs into `scan_logs`, `batch_jobs`, or `analyst_feedback`, `redact_url_for_storage()` replaces query parameter values with short deterministic hashes (`sha256_<8hex>`) and redacts embedded userinfo passwords.
- **Visible Fallback Mode:** If MongoDB Atlas is unreachable, the backend activates `in_memory_buffer` and exposes `using_in_memory_fallback: true` on `/health` plus a visible warning banner in the Dashboard.

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Service health, startup model warmup status, and database/fallback visibility |
| `POST` | `/api/v1/scan` | Single URL inspection (`model_version`, `verdict_source`, `model_latency_ms`, `latency_ms`, separated attention & rule tokens) |
| `GET` | `/api/v1/scan/{scan_id}` | Retrieve stored scan record by ID |
| `POST` | `/api/v1/batch` | Batch scan up to 500 JSON URLs (`/api/v1/batch/scan` alias supported) |
| `POST` | `/api/v1/batch/upload-csv` | Upload `.csv` / `.txt` URL list for bulk scanning |
| `POST` | `/api/v1/batch/export-csv` | Export batch scan results as CSV |
| `GET` | `/api/v1/analytics` | Live telemetry counts, latency by inference mode, and DB status (`/overview` alias) |
| `GET` | `/api/v1/analytics/benchmarks` | Held-out test benchmarks (`metrics.json` & `distillation_benchmark.json`) + separated IEEE paper metrics |
| `GET` | `/api/v1/logs` | Paginated redacted audit logs with verdict and search filters |
| `POST` / `GET` | `/api/v1/feedback` | Submit or list analyst false-positive/false-negative corrections |

---

## Known Limitations & Historical Reports

- **Dataset Scale:** Evaluated on a `30,000`-URL UCI PhiUSIIL stratified subset (`test.csv` `n=3,000`) rather than the paper's `121,966`-URL private compilation.
- **Tokenizer Information Loss:** Delimiter and stopword stripping per the abstract reduces training URLs to an average of `2.38` tokens, discarding protocol (`http`/`https`) and structural markers used heavily by surface baselines.
- **Live E2E CPU Extraction Latency:** Distilled INT8 ONNX classifier inference runs in `4.01 ms` (`2.40 ms` FP32), but uncached per-request transformer encoding (`DistilBERT` + `DistilRoBERTa` + `DistilGPT-2`) takes `~3.6 s` on CPU.
- **MongoDB Atlas Network Reachability:** Hosts that block outbound Atlas TLS traffic fall back to `in_memory_buffer` (non-persistent across process restarts).
- **Superseded Pre-Remediation Audit Reports:** Original November 2026 audit files in `audit-reports/01`–`09` carry `SUPERSEDED — see PROJECT_AUDIT_REPORT.md` banners for archival traceability; authoritative current results live in [`RESULTS.md`](RESULTS.md), [`data/DATASET_CARD.md`](data/DATASET_CARD.md), and [`TASK_CHECKLIST.md`](TASK_CHECKLIST.md).

---

## Citation

If you use TrackPhish or this codebase in academic work, please cite the original IEEE TIFS paper:

```bibtex
@article{trackphish2025,
  author={Kondaiah, Cheemaladinne and Pais, Alwyn Roshan and Rao, Routhu Srinivasa},
  journal={IEEE Transactions on Information Forensics and Security}, 
  title={TrackPhish: A Multi-Embedding Attention-Enhanced 1D CNN Model for Phishing URL Detection}, 
  year={2025},
  volume={20},
  pages={12188--12198},
  doi={10.1109/TIFS.2025.3629558}
}
```
