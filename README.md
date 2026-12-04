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

---

# COMPLETE PROJECT AUDIT AND ABSTRACT COMPLIANCE REPORT

## 1. Audit Date, Recovery Window & Actual Execution Duration

- **Initial Audit:** `2026-12-03T21:51:56+05:30` to `2026-12-03T22:03:03+05:30` (**~11 minutes**).
- **Recovery & Verification Pass (Phases 1–4):** `2026-12-03T22:05:18+05:30` to `2026-12-03T23:21:00+05:30` (**~45 minutes active execution**, `~75 minutes` wall-clock including a 30-min sandbox socket hang on `TestClient` before running `TestClient`/server checks outside sandbox).
- **Approved Phase 1 Local Execution & Phase 2 Colab Handoff Prep:** Completed `2026-12-04T00:12+05:30` (~15 minutes active execution after context handoff).
- **Primary Specifications Audited Against:**
  - Approved Project Abstract: [`TrackPhish_Phishing_URL_Detection_Abstract.pdf`](file:///f:/Projects/url-detection/TrackPhishing_Phishing_URL_Detection_Abstract.pdf) (5 pages)
  - Reference IEEE TIFS 2025 Base Paper: [`TrackPhish_Phishing_URL_Detection_ ieee paper.pdf`](file:///f:/Projects/url-detection/TrackPhish_Phishing_URL_Detection_%20ieee%20paper.pdf) (Vol. 20, pp. 12188–12198, DOI `10.1109/TIFS.2025.3629558`)

---

## 2. Executive Summary

Between the initial inspection (`18.1%` strict / `53.2%` weighted; `30.0%` strict / `60.0%` abstract) and the Phase 1–4 recovery pass, all dependency, security, configuration, and merge-conflict blockers were resolved without model retraining or fake fallbacks:

1. **Recovered & Fixed in Phase 1–2:**
   - **INT8 ONNX Student Recovered (`94,416 B`):** Quantized directly from the existing FP32 [`trackphish_student.onnx`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/onnx/trackphish_student.onnx) (`356,097 B`, `88,583` params) via `DistillationManager.quantize_student_to_int8()` — `0.0000` probability diff on 10-sample batch check, `1.254 ms` avg CPU forward (`0.257 ms` FP32).
   - **Dependencies Repaired:** Installed `gensim==4.4.0` (compatible with existing `numpy==1.26.4`, `scipy==1.15.3`, `torch==2.13.0+cpu`), updated [`requirements.txt`](file:///f:/Projects/url-detection/requirements.txt), [`requirements-train.txt`](file:///f:/Projects/url-detection/requirements-train.txt), [`backend/Dockerfile`](file:///f:/Projects/url-detection/backend/Dockerfile), and [`render.yaml`](file:///f:/Projects/url-detection/render.yaml), and made `TokenExplainabilityEngine` lazy-load missing embedders while failing loudly with HTTP `503` on model-dependent endpoints.
   - **Security Corrections Applied:** Scrubbed hardcoded MongoDB Atlas credentials from [`backend/core/config.py`](file:///f:/Projects/url-detection/backend/core/config.py), [`render.yaml`](file:///f:/Projects/url-detection/render.yaml), [`docker-compose.yml`](file:///f:/Projects/url-detection/docker-compose.yml), and [`.env.example`](file:///f:/Projects/url-detection/.env.example); escaped MongoDB `$regex` search input in [`db.py`](file:///f:/Projects/url-detection/backend/core/db.py#L211); tightened CORS origins in [`config.py`](file:///f:/Projects/url-detection/backend/core/config.py) & [`main.py`](file:///f:/Projects/url-detection/backend/main.py). *(Note: Git history commits `f0143c7`–`a7b25eb` still contain the old password, so **MongoDB Atlas password rotation is mandatory**.)*
   - **Merge Conflict Resolved & Frontend Built:** Resolved `<<<<<<< HEAD` markers in [`audit-reports/PROJECT_AUDIT_REPORT.md`](file:///f:/Projects/url-detection/audit-reports/PROJECT_AUDIT_REPORT.md) preserving both historical and remediated findings; installed frontend npm packages (`23` packages) and built [`frontend/dist`](file:///f:/Projects/url-detection/frontend/dist/index.html) (`vite build`, `798 ms`).
   - **Live Backend & Test Suite Verified:** `uvicorn backend.main:app` started cleanly and served `/`, `/health`, `/api/v1/analytics`, `/api/v1/analytics/benchmarks`, `/api/v1/logs`, `/api/v1/feedback` (`200`), invalid URL `400`, and `/api/v1/scan` `503` (loud missing-artifact error). `pytest -v` collected all **`39`** tests with **0 collection errors** (**`29 passed, 10 failed`** — all 10 failures caused strictly by unrecoverable gitignored datasets/embeddings/`.pt` checkpoints).
2. **Phase 1 Local Execution & Phase 2 Preparation Completed (`2026-12-04T00:12+05:30`):**
   - **Stratified Datasets & External Benchmark Generated:** Downloaded UCI `phiusiil.zip` (`15,376,007` B; `233,960` cleaned URLs after dedup & dropping `2` conflicting-label keys) and generated `0`-URL-overlap splits [`train.csv`](file:///f:/Projects/url-detection/data/processed/train.csv) (`24,000` URLs, `893,493` B), [`val.csv`](file:///f:/Projects/url-detection/data/processed/val.csv) (`3,000` URLs, `108,102` B), and [`test.csv`](file:///f:/Projects/url-detection/data/processed/test.csv) (`3,000` URLs, `109,736` B; hostname overlap `46` train-val, `43` train-test, `14` val-test). Prepared independent external benchmark [`external_benchmark.csv`](file:///f:/Projects/url-detection/data/processed/external_benchmark.csv) (`3,739` URLs, `244,205` B: `1,883` legit / `1,856` phish from HuggingFace `pirocheto/phishing-url` `test.parquet`, `0` URL overlap with PhiUSIIL, `36` train host overlap). *Formal scope note:* `30,000`-URL subset + `3,739`-URL external benchmark is an approved B.Tech project deviation from the abstract's `121,966` URLs and does not claim exact `121,966`-URL scale parity.
   - **Dual Preprocessing & Static Embeddings Generated:** Built paper [`vocab.json`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/vocab.json) (`2,624` tokens, `2.42` mean tokens/URL) and enhanced [`vocab_enhanced.json`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/vocab_enhanced.json) (`2,671` tokens, `10.82` mean tokens/URL), plus 6 static embedding artifacts (`word2vec.model`, `word2vec_enhanced.model`, `fasttext.model`, `fasttext_enhanced.model`, `glove_100d.npz`, `glove_enhanced_100d.npz`).
   - **Colab Notebook & Subsequent-Phase Code Prepared:** Updated [`colab_extract_transformers.ipynb`](file:///f:/Projects/url-detection/colab_extract_transformers.ipynb) (`9` cells, AST-verified, `0` tokenizer diffs across all `3,000` `test.csv` URLs) for frozen `bert-base-uncased`, `roberta-base`, `gpt2`, and `xlm-roberta-base`; added [`raw_student.py`](file:///f:/Projects/url-detection/ml_pipeline/models/raw_student.py), [`baselines.py`](file:///f:/Projects/url-detection/ml_pipeline/models/baselines.py), [`distill_standalone.py`](file:///f:/Projects/url-detection/ml_pipeline/training/distill_standalone.py), [`run_ablations.py`](file:///f:/Projects/url-detection/ml_pipeline/training/run_ablations.py), and bit-exact [`raw_url_encoder.js`](file:///f:/Projects/url-detection/chrome_extension/raw_url_encoder.js).
   - **Still Awaited (Phase 2 Colab -> Phases 3–9):** Contextual transformer caches (`trans_*.npy`, `trans_enh_*.npy`, `transformer_pca*.npz`), newly trained teacher/student/baseline `.pt` checkpoints, and `standalone_student_int8.onnx` await execution of [`colab_extract_transformers.ipynb`](file:///f:/Projects/url-detection/colab_extract_transformers.ipynb) on Google Colab T4.
3. **Updated Summary Numbers (Post-Recovery):**
   - **Strict Verified Abstract Compliance:** **`30.0%`** (`6 / 20` requirements) | **With Partial Credit:** **`62.5%`** (up from `60.0%`)
   - **Weighted Overall Project Completion:** **`24.4%` strict** / **`57.7%` estimated** (up from `18.1%` / `53.2%`)
   - **Base Paper Reproduction (Current Disk State):** **`6.7%` strict** / **`50.0%` estimated**
   - **Final Submission Verdict:** **`NOT READY FOR SUBMISSION.`** (blocked on missing dataset splits, embeddings, and `.pt` checkpoints, plus missing LSTM/RNN/single-embedding ablations).

---

## 3. Project Overview

| Layer | Key Files | Current State on Disk |
|---|---|---|
| **Preprocessing & Guards** | [`url_sanitizer.py`](file:///f:/Projects/url-detection/ml_pipeline/preprocessing/url_sanitizer.py), [`free_host_analyzer.py`](file:///f:/Projects/url-detection/ml_pipeline/preprocessing/free_host_analyzer.py), [`homoglyph_guard.py`](file:///f:/Projects/url-detection/ml_pipeline/preprocessing/homoglyph_guard.py), [`lexical_entropy.py`](file:///f:/Projects/url-detection/ml_pipeline/preprocessing/lexical_entropy.py) | Operational and verified via `pytest` (`test_sanitizer.py` 9/9 passed) and offline smoke tests. |
| **Datasets** | [`prepare_dataset.py`](file:///f:/Projects/url-detection/ml_pipeline/data/prepare_dataset.py), [`DATASET_CARD.md`](file:///f:/Projects/url-detection/data/DATASET_CARD.md), [`train.csv`](file:///f:/Projects/url-detection/data/processed/train.csv), [`external_benchmark.csv`](file:///f:/Projects/url-detection/data/processed/external_benchmark.csv) | **GENERATED (Phase 1):** `30,000` stratified UCI PhiUSIIL URLs (`24k/3k/3k`, `0` URL leakage) + `3,739` independent external benchmark URLs. Approved deviation from `121,966` documented. |
| **Embeddings** | [`train_static.py`](file:///f:/Projects/url-detection/ml_pipeline/embeddings/train_static.py), [`static_embeddings.py`](file:///f:/Projects/url-detection/ml_pipeline/embeddings/static_embeddings.py), [`colab_extract_transformers.ipynb`](file:///f:/Projects/url-detection/colab_extract_transformers.ipynb), [`transformer_embeddings.py`](file:///f:/Projects/url-detection/ml_pipeline/embeddings/transformer_embeddings.py) | **STATIC GENERATED / COLAB READY:** Paper & enhanced `Word2Vec`/`FastText`/`GloVe` models + `vocab{,_enhanced}.json` generated on disk; [`colab_extract_transformers.ipynb`](file:///f:/Projects/url-detection/colab_extract_transformers.ipynb) ready for T4 extraction. |
| **Neural Models & KD** | [`fusion_attention.py`](file:///f:/Projects/url-detection/ml_pipeline/models/fusion_attention.py), [`trackphish_1dcnn.py`](file:///f:/Projects/url-detection/ml_pipeline/models/trackphish_1dcnn.py), [`student_distiller.py`](file:///f:/Projects/url-detection/ml_pipeline/models/student_distiller.py), [`train.py`](file:///f:/Projects/url-detection/ml_pipeline/training/train.py), [`distill.py`](file:///f:/Projects/url-detection/ml_pipeline/training/distill.py) | PyTorch architectures verified via forward pass; FP32 `trackphish_student.onnx` (`356,097 B`) & recovered INT8 `trackphish_student_int8.onnx` (`94,416 B`) verified in ONNX Runtime (`0.257 ms` / `1.254 ms` model forward). `.pt` checkpoints **missing** on disk. |
| **Evaluation Reports** | [`evaluate.py`](file:///f:/Projects/url-detection/ml_pipeline/training/evaluate.py), [`metrics.json`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/reports/metrics.json), [`distillation_benchmark.json`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/reports/distillation_benchmark.json), [`RESULTS.md`](file:///f:/Projects/url-detection/RESULTS.md) | Saved reports from `2026-12-01`/`2026-12-03` are internally consistent arithmetically, but cannot be re-executed on disk today without data/checkpoints. |
| **Backend & DB** | [`backend/main.py`](file:///f:/Projects/url-detection/backend/main.py), [`inference_service.py`](file:///f:/Projects/url-detection/backend/services/inference_service.py), [`db.py`](file:///f:/Projects/url-detection/backend/core/db.py) | `uvicorn` starts cleanly; `/health`, `/analytics`, `/logs`, `/feedback` (`200`), `400` validation, and `503` missing-artifact behavior verified. Secrets scrubbed; Atlas unconfigured/offline (`in_memory_buffer`). |
| **Frontend & Extension** | [`frontend/src/*`](file:///f:/Projects/url-detection/frontend/src/App.jsx), [`chrome_extension/*`](file:///f:/Projects/url-detection/chrome_extension/manifest.json) | `frontend` built cleanly (`vite build`, `798 ms`) and served HTTP `200` at `/`; live Chrome DevTools rendering pending host browser debugging permission; extension calls backend REST API. |

---

## 4. Abstract Requirements Traceability Matrix

Allowed statuses: `IMPLEMENTED AND VERIFIED` (`1.0`) | `IMPLEMENTED BUT NOT VERIFIED` (`0.5`) | `PARTIALLY IMPLEMENTED` (`0.5`) | `NOT IMPLEMENTED` (`0.0`) | `INCORRECTLY IMPLEMENTED` (`0.0`).

| ID | Abstract Requirement | Implementation Location | Verification Evidence | Status | Missing Work |
|---|---|---|---|---|---|
| **R01** | Zero-live-visit inspection directly from raw URL strings without opening webpage HTML/JS | `ml_pipeline/preprocessing/url_sanitizer.py`, `ml_pipeline/training/explainability.py`, `backend/services/inference_service.py` | Inspected code: zero HTML/JS crawlers; offline mode disables network calls. (Optional shortener expansion uses `HEAD`-only requests.) | `IMPLEMENTED AND VERIFIED` | Disclose conditional network exception when shortener expansion is enabled. |
| **R02** | Zero third-party metadata dependency (no WHOIS, DNS records, Alexa/page rank, search lookups) | `ml_pipeline/preprocessing/{free_host_analyzer,homoglyph_guard,lexical_entropy,url_sanitizer}.py` | Inspected code: zero WHOIS/Alexa/VirusTotal/SafeBrowsing calls (only local `socket.getaddrinfo` SSRF check inside optional shortener expansion). | `IMPLEMENTED AND VERIFIED` | None (offline evaluation disables shortener DNS/HTTP). |
| **R03** | URL preprocessing: normalization, delimiter segmentation, domain/subdomain/path/query extraction, stopword removal, tokenization, 128-token padding/truncation | `ml_pipeline/preprocessing/url_sanitizer.py`, `ml_pipeline/preprocessing/build_vocab.py`, `ml_pipeline/artifacts/vocab.json` | `pytest tests/test_sanitizer.py` passed `9/9`; `vocab.json` contains `2,598` tokens built from `24,000` train URLs. | `IMPLEMENTED AND VERIFIED` | Rebuild `vocab.json` if dataset changes. |
| **R04** | Traditional embeddings: Word2Vec (CBOW/Skip-Gram), FastText (subword char n-grams), GloVe (100d each = 300d) | `ml_pipeline/embeddings/train_static.py`, `ml_pipeline/embeddings/static_embeddings.py` | `gensim==4.4.0` now installed and added to `requirements.txt` (`StaticEmbeddingExtractor` imports cleanly), **but** `word2vec.model`, `fasttext.model`, `glove_100d.npz` remain **missing** on disk. | `PARTIALLY IMPLEMENTED` | Regenerate static artifacts from `train.csv` (or restore backup). |
| **R05** | Transformer embeddings: BERT, RoBERTa, GPT-2 (128d contextual vectors) | `ml_pipeline/embeddings/extract_transformers.py`, `ml_pipeline/embeddings/transformer_embeddings.py`, `colab_extract_transformers.ipynb` | Uses frozen distilled variants (`distilbert-base-uncased` 43d, `distilroberta-base` 43d, `distilgpt2` 42d) + PCA instead of full BERT/RoBERTa/GPT-2; `transformer_pca.npz` and `trans_*.npy` caches are **missing** on disk. | `PARTIALLY IMPLEMENTED` | Restore/regenerate `transformer_pca.npz` and `trans_{train,val,test}.npy` (Colab/GPU or local extraction); document distilled-encoder deviation. |
| **R06** | Multi-embedding concatenation (428d) + Scaled Dot-Product Fusion Attention highlighting suspicious tokens | `ml_pipeline/models/fusion_attention.py`, `ml_pipeline/training/explainability.py` | Verified PyTorch `FusionAttentionModule` (4 heads, 128d, padding mask, residual LayerNorm) via forward smoke test (`attn_pad_zero=True`), **but** trained `.pt` weights are missing so live attention weights cannot be generated. | `PARTIALLY IMPLEMENTED` | Restore/train teacher checkpoints so attention reflects trained weights. |
| **R07** | 1D CNN classifier: 2×Conv1D(128, k=3, ReLU) → GlobalMaxPool → Dense(256, 128) → Dropout(0.2) → Sigmoid | `ml_pipeline/models/trackphish_1dcnn.py`, `ml_pipeline/training/train.py` | PyTorch architecture verified (`paper` `aux_dim=0`: 500,613 params; `enhanced` `aux_dim=6`: 500,619 params; `BCEWithLogitsLoss` + `sigmoid`), **but** `.pt` checkpoints are **missing** on disk (`test_teacher_models.py::test_real_checkpoints_exist_and_load` FAILED). | `PARTIALLY IMPLEMENTED` | Restore or retrain `trackphish_teacher_paper.pt` and `trackphish_teacher_enhanced.pt`. |
| **R08** | Stratified dataset of 121,966 URLs (84,955 legitimate / 37,011 phishing, 80:20 split) | `ml_pipeline/data/prepare_dataset.py`, `data/DATASET_CARD.md`, `tests/test_dataset_splits.py` | Script targets a different dataset/scale (`30,000`-URL UCI PhiUSIIL subset, 80/10/10 split), **and** `data/processed/{train,val,test}.csv` are **missing** on disk (`test_dataset_splits.py` FAILED 2/2). | `PARTIALLY IMPLEMENTED` | Run `prepare_dataset.py` (or source 121,966-URL compilation if exact dataset parity is required). |
| **R09** | Reported performance targets (`95.41%` Acc, `94.88%` Recall, `93.10%` F1, `1.44%` FPR) | `ml_pipeline/training/evaluate.py`, `ml_pipeline/artifacts/reports/metrics.json`, `RESULTS.md` | Saved `metrics.json` reports `89.63%` (Paper) / `89.97%` (Enhanced) / `90.43%` (INT8 Student) on 3k PhiUSIIL subset (lower than paper on different data); cannot re-run live without data/checkpoints. | `PARTIALLY IMPLEMENTED` | Restore data/checkpoints to re-verify `evaluate.py`; note dataset/tokenization gap honestly. |
| **R10** | `98.55%` external benchmark accuracy & outperforming LSTM, RNN, and single-embedding baselines | `ml_pipeline/training/evaluate.py` | Only TF-IDF+LR (`99.77%` on PhiUSIIL) and Paper vs Enhanced Teacher exist. **Zero** LSTM, RNN, single-embedding ablation, or external D1 benchmark implementations exist. | `NOT IMPLEMENTED` | Implement LSTM, RNN, single-embedding baselines, and external benchmark script if required for viva. |
| **R11** | Enhancement 1a: Path-aware sub-domain & free-hosting guard (Google Sites, Wix, WordPress) | `ml_pipeline/preprocessing/free_host_analyzer.py`, `ml_pipeline/preprocessing/lexical_entropy.py`, `ml_pipeline/inference/decision.py` | Verified on offline fixtures: flags `sites.google.com` phishing (`fh_risk=0.92`, `guard_override`) while leaving benign `sites.google.com` note page legitimate (`fh_risk=0.35`). | `IMPLEMENTED AND VERIFIED` | None. |
| **R12** | Enhancement 1b: Short-URL unroller with SSRF protections | `ml_pipeline/preprocessing/free_host_analyzer.py` (`safe_expand_short_url`, `_validate_url_ssrf`) | Verified 17 shorteners, `HEAD`-only, 3-hop cap, 3s timeout, localhost `127.0.0.1` SSRF block (`blocked_ssrf:blocked_ip:127.0.0.1`), and mocked 301 redirect expansion. | `IMPLEMENTED AND VERIFIED` | Requires network access when enabled (conditional exception to offline inspection). |
| **R13** | Enhancement 2a: Punycode/IDN decoding & Unicode homoglyph normalization (Cyrillic, Greek, Arabic, CJK) | `ml_pipeline/preprocessing/homoglyph_guard.py` | Verified on `xn--pple-43d.com` (Punycode Apple spoof), `pаypal.com` (Cyrillic `а`), and `https://例え.テスト/ホーム` (legitimate Japanese IDN not misflagged). | `IMPLEMENTED AND VERIFIED` | None. |
| **R14** | Enhancement 2b: Multilingual XLM-RoBERTa embedding integration | `ml_pipeline/embeddings/transformer_embeddings.py`, `ml_pipeline/config.py` | `ENABLE_XLMR_FOR_IDN` defaults to `false`; uses untrained random orthonormal projection (`_build_orthonormal_projection`) instead of trained/PCA projection; unverified with real XLM-R weights. | `PARTIALLY IMPLEMENTED` | Enable/verify real `xlm-roberta-base` path with trained projection (or obtain guide sign-off to scope out). |
| **R15** | Enhancement 3: Knowledge distillation + ONNX INT8 quantization & `<50 ms` inference latency | `ml_pipeline/models/student_distiller.py`, `ml_pipeline/training/distill.py`, `ml_pipeline/artifacts/onnx/{trackphish_student,trackphish_student_int8}.onnx` | FP32 (`356,097 B`, `0.257 ms` forward) & recovered INT8 ONNX (`94,416 B`, `1.254 ms` forward, `0.0` prob diff on random batch) verified; **however**, `trackphish_student.pt` is **missing**, and student still requires 428d teacher-side Transformer embeddings (`~3.6 s` E2E, NOT `<50 ms`). | `PARTIALLY IMPLEMENTED` | Restore `trackphish_student.pt`; build standalone raw-ID student for true `<50 ms` E2E inference. |
| **R16** | Enhancement 4a: Chrome Browser Extension (MV3) with real-time link protection & edge inference | `chrome_extension/{manifest.json,popup.html,popup.js,background.js}` | Least-privilege MV3 popup calls FastAPI REST API (NOT browser-local ONNX edge inference); manual scan only (no automatic link/navigation interception); not live-tested in Chrome. | `PARTIALLY IMPLEMENTED` | Live-test unpacked extension against running backend; add ONNX Runtime Web or document remote-API architecture. |
| **R17** | Enhancement 4b: FastAPI backend API & input validation | `backend/{main.py,routers/*,schemas/*,services/*}` | Live `uvicorn` verified `/health`, `/analytics`, `/benchmarks`, `/logs`, `/feedback` (`200`), invalid URL `400`, and `/scan` `503` (missing embeddings); `onnx_student` still routes through Teacher+Transformers. | `PARTIALLY IMPLEMENTED` | Restore embeddings/checkpoints for live `/scan` & `/batch`; decouple `onnx_student` from Teacher forward pass. |
| **R18** | Enhancement 4c: Explainable SOC React Dashboard | `frontend/src/{App.jsx,pages/*,components/*,api/trackphishApi.js}` | `npm install` + `vite build` succeeded (`798 ms`) and `/` served HTTP `200`; live Chrome DevTools inspection timed out waiting for host browser remote-debugging permission. | `IMPLEMENTED BUT NOT VERIFIED` | Click-through verify all pages in a live browser session with remote debugging or local Chrome. |
| **R19** | MongoDB threat telemetry & privacy-safe logging | `backend/core/db.py`, `backend/core/config.py` | Exposed credentials scrubbed from configs; `$regex` escaped; `redact_url_for_storage()` SHA-256 query redaction verified live via `/api/v1/feedback`; live Atlas connection pending user credentials/network (`in_memory_buffer` active). | `PARTIALLY IMPLEMENTED` | Rotate Atlas password; verify live Atlas persistence with env-var `MONGODB_URI`. |
| **R20** | Software & hardware stack reproducibility (`requirements.txt`, `Dockerfile`, `render.yaml`, `pytest`) | `requirements.txt`, `requirements-train.txt`, `backend/Dockerfile`, `render.yaml`, `tests/*` | Fixed `requirements.txt`, `Dockerfile`, `render.yaml`, and `PROJECT_AUDIT_REPORT.md` merge conflict; `pytest -v` collects all `39` tests cleanly (`29 passed, 10 failed` strictly on missing data/embeddings/`.pt`). | `PARTIALLY IMPLEMENTED` | Restore/regenerate dataset splits, embeddings, and `.pt` checkpoints so all 39 tests pass. |

---

## 5. IEEE Base Paper Methodology

Reference: Cheemaladinne Kondaiah, Alwyn Roshan Pais, and Routhu Srinivasa Rao, *"TrackPhish: A Multi-Embedding Attention-Enhanced 1D CNN Model for Phishing URL Detection"*, *IEEE Transactions on Information Forensics and Security (TIFS)*, Vol. 20, pp. 12188–12198, 2025, DOI: `10.1109/TIFS.2025.3629558`.

- **Research Objective:** Detect phishing URLs from raw URL strings without third-party lookups (WHOIS/DNS/Alexa) or live webpage crawling (avoiding drive-by malware), while balancing accuracy and client-side adaptability.
- **Dataset Sources & Distribution (Table I):** `121,966` total URLs (`84,955` legitimate from Alexa Top Sites top/medium/low tiers + Common Crawl; `37,011` phishing from PhishTank + OpenPhish; `80:20` train/test split; duplicates removed; `0` = benign, `1` = phishing).
- **URL Preprocessing Methodology (Section III.B, Fig. 2):** Raw URL → normalize text → remove unnecessary characters / segment URL → remove stopwords → word-level tokenization.
- **Traditional Embeddings (Section III.C):** Word2Vec (CBOW & Skip-Gram), FastText (subword character n-grams for OOV robustness), GloVe (global co-occurrence matrix factorization).
- **Transformer Embeddings (Section III.D):** BERT (bidirectional), RoBERTa (dynamic masking), GPT-2 (autoregressive), fine-tuned/adapted on URL tokens.
- **Fusion Attention Mechanism (Section III.E, Fig. 4–5):** Concatenates traditional + transformer embeddings, applies scaled dot-product self-attention ($\mathrm{softmax}(QK^T/\sqrt{d_k})V$), and visualizes token-importance heatmaps (`login`, `signin`, `paypal`, etc.).
- **1D CNN Classification (Section III.F, Fig. 6):** Input → Attention Layer → `Conv1D(128, k=3, ReLU)` → `Conv1D(128, k=3, ReLU)` → `GlobalMaxPooling` → `Dropout(0.2)` → `Dense(256, ReLU)` → `Dropout(0.2)` → `Dense(128, ReLU)` → `Output(1, Sigmoid)`.
- **Experimental Setup & Deployment (Section V.A, Table VIII):** Client-server REST API + UI hosted on 16-core Intel Xeon Ubuntu server (`2.67 GHz`, `64 GB RAM`, `100 Mbps`); `3.2M` parameters, `12 MB` model size, `0.55 s` (`550 ms`) for 1 URL, `0.74 s` (10), `1.73 s` (100), `10.50 s` (1,000), `124.10 s` (10,000).
- **Published Performance & Ablation (Tables II–VII):**
  - Table II (Word Embeddings): LSTM `90.39%` Acc (`84.29%` F1), RNN `90.02%` Acc (`82.80%` F1), 1D CNN `91.19%` Acc (`88.11%` Pre, `88.72%` Rec, `7.43%` FPR, `87.91%` F1).
  - Table III (Transformer Embeddings): LSTM `89.90%` (`84.37%` F1), RNN `89.60%` (`82.40%` F1), 1D CNN `90.98%` (`85.13%` Pre, `85.17%` Rec, `7.01%` FPR, `84.95%` F1).
  - Table IV (Combined Embeddings, no attention): LSTM `92.67%` (`86.12%` F1), RNN `91.85%` (`84.33%` F1), 1D CNN `93.38%` (`88.60%` Pre, `86.89%` Rec, `4.19%` FPR, `87.73%` F1).
  - Table V (Proposed Model): **Accuracy `95.41%`, Precision `94.40%`, Recall `94.88%`, FPR `1.44%`, F-measure `93.10%`**.
  - Table VI (Existing Works): D1 dataset: W1 Sahingoz `97.98%`, W2 Jalil `96.85%`, **W3 Ours `98.55%`** (`98.20%` Pre, `98.96%` Rec, `98.50%` F1); D2 dataset: W4 `92.20%`, W5 Rao `94.26%`, **W6 Ours `95.41%`**.
  - Table VII (Ablation): Word+CNN `91.19%` → Word+Attn+CNN `92.16%`; Transformer+CNN `90.98%` → Transformer+Attn+CNN `94.28%`; Combined+CNN `93.38%` → Combined+Attn+CNN `95.41%`.
- **Internal Consistency Flags in Published Paper (Preserved As-Published):**
  1. In **Table V**, **Table VI (W6)**, and **Table VII (Row 6)**, Precision = `94.40%` and Recall = `94.88%` yield harmonic mean $F_1 = \frac{2 \times 94.40 \times 94.88}{94.40 + 94.88} = 94.64\%$, yet the paper prints **`93.10%`**. Similar minor arithmetic mismatches appear in Table II 1D CNN (`88.41%` vs `87.91%`), Table III 1D CNN (`85.15%` vs `84.95%`), and Table VII Row 2 (`89.88%` vs `88.20%`).
  2. In **Table VI**, column `W4` is captioned `W4 (Jalil et al.)`, whereas Section IV.G prose identifies `W4` as *"Sajjad et al. work on the D2 dataset"*, and incorrectly states *"the greater recall of W6 makes it more effective in detecting legitimate sites"* (Recall measures True Positive Rate on phishing sites, not True Negative Rate on legitimate sites).
- **Paper-Identified Limitations (Section V.C):** (1) Misclassifies phishing hosted on free platforms (`sites.google.com`, `wix`, `wordpress`) or compromised servers; (2) No visual mimicry handling and fails on URL shorteners / `data:` URLs; (3) English-only lexical reliance fails on non-Latin scripts / IDN homoglyphs (Cyrillic, Arabic, Chinese); (4) Memory constraints forced averaging document sizes.

---

## 6. Base Paper Reproduction Analysis

| Component | IEEE Implementation | Our Implementation | Evidence | Reproduction Status |
|---|---|---|---|---|
| **Dataset** | `121,966` URLs (PhishTank, OpenPhish, Alexa, Common Crawl), 80/20 | Code targets `30,000`-URL UCI PhiUSIIL subset (80/10/10); **processed CSVs missing on disk** | `ml_pipeline/data/prepare_dataset.py`, `data/DATASET_CARD.md` | **Simplified implementation (and missing on disk)** |
| **URL preprocessing** | Normalize, strip chars, segment, remove stopwords, tokenize | `URLSanitizer`: normalize, delimiter regex, stopword removal, 128-token pad/truncation | `ml_pipeline/preprocessing/url_sanitizer.py`, `vocab.json`, `test_sanitizer.py` (9/9) | **Fully reproduced** |
| **Word2Vec** | Word2Vec (CBOW/Skip-Gram) | Gensim Skip-Gram `100d` code; **`gensim` missing in env & `word2vec.model` missing on disk** | `train_static.py`, `static_embeddings.py` | **Reproduced with modifications (unrunnable on disk)** |
| **FastText** | FastText subword embeddings | Gensim FastText `100d` (`n=3..6`) code; **`fasttext.model` missing on disk** | `train_static.py`, `static_embeddings.py` | **Reproduced with modifications (unrunnable on disk)** |
| **GloVe** | GloVe co-occurrence vectors | PyTorch co-occurrence GloVe `100d` code; **`glove_100d.npz` missing on disk** | `train_static.py`, `static_embeddings.py` | **Reproduced with modifications (unrunnable on disk)** |
| **BERT** | Fine-tuned BERT embeddings | Frozen `distilbert-base-uncased` + train-only PCA `43d`; **`transformer_pca.npz`/caches missing** | `extract_transformers.py`, `transformer_embeddings.py` | **Simplified implementation (missing on disk)** |
| **RoBERTa** | Fine-tuned RoBERTa embeddings | Frozen `distilroberta-base` + train-only PCA `43d`; **artifacts missing** | `extract_transformers.py`, `transformer_embeddings.py` | **Simplified implementation (missing on disk)** |
| **GPT-2** | Fine-tuned GPT-2 embeddings | Frozen `distilgpt2` + train-only PCA `42d`; **artifacts missing** | `extract_transformers.py`, `transformer_embeddings.py` | **Simplified implementation (missing on disk)** |
| **Multi-embedding fusion** | Concatenation of traditional + transformer vectors | Concatenates `[300d + 128d] -> [128, 428]`; inputs missing on disk | `train.py:130`, `explainability.py:73` | **Functionally equivalent (inputs missing)** |
| **Attention mechanism** | Scaled dot-product self-attention + token heatmap | `FusionAttentionModule` (4 heads, 128d, mask, `[0,1]` weights) verified via forward pass; weights missing | `fusion_attention.py`, PyTorch smoke test | **Functionally equivalent (weights missing)** |
| **1D CNN** | `2×Conv1D(128, k=3, ReLU)` → `GMP` → `Dense(256, 128)` → `Drop(0.2)` → `Sigmoid` | `TrackPhish1DCNN` matches (`paper` `aux_dim=0` + `enhanced` `aux_dim=6` using `BCEWithLogitsLoss`); checkpoints missing | `trackphish_1dcnn.py`, PyTorch smoke test | **Reproduced with modifications (checkpoints missing)** |
| **Model training** | Trained on 80% split | `train.py` (`Adam`, `lr=1e-3`, `pos_weight`, early stopping) + `training_history.json` saved; `.pt` missing | `train.py`, `training_history.json` | **Reproduced with modifications (checkpoints missing)** |
| **Evaluation** | Acc, Pre, Rec, FPR, F1 on 20% test split | `evaluate.py` + saved `metrics.json` (on 3k PhiUSIIL subset); cannot re-run on disk without splits/ckpts | `evaluate.py`, `metrics.json` | **Reproduced with modifications (unverified live)** |
| **Baseline comparisons** | LSTM, RNN, single-embedding ablations, W1–W5 | Only TF-IDF+LR baseline & Paper (`aux=0`) vs Enhanced (`aux=6`) teachers; **no LSTM/RNN/ablations/D1** | `evaluate.py` | **Not reproduced** |
| **Application deployment** | Client-server REST API + UI (`0.55 s` single URL) | FastAPI + React + MV3 Extension + MongoDB + ONNX; currently crashes on import (`gensim` missing) | `backend/`, `frontend/`, `chrome_extension/` | **Reproduced with modifications (broken runtime on disk)** |

**Overall Reproduction Assessment:** The **source code** is a genuine reproduction of the TrackPhish architecture with practical hardware adaptations (frozen distilled transformers + PCA, 30k PhiUSIIL subset) and engineering enhancements. However, on the **current disk checkout**, only the preprocessing/guard modules and a single FP32 ONNX graph are runnable; the core neural training/inference pipeline cannot execute end-to-end without restoring dependencies (`gensim`), dataset splits, embedding files, and checkpoints.

---

## 7. Dataset Verification

- **Abstract Requirement:** `121,966` URLs (`84,955` legitimate, `37,011` phishing, `80:20` split) from PhishTank, OpenPhish, Alexa, and Common Crawl.
- **Project Implementation ([`prepare_dataset.py`](file:///f:/Projects/url-detection/ml_pipeline/data/prepare_dataset.py), [`DATASET_CARD.md`](file:///f:/Projects/url-detection/data/DATASET_CARD.md)):**
  - Uses **UCI PhiUSIIL Phishing URL Dataset** (ID 967, `235,795` raw rows, label inverted so `1=phishing`, `0=legitimate`) downsampled to a **`30,000`-URL stratified subset** (`80/10/10`: `24,000` train / `3,000` val / `3,000` test; `69.65%` legit / `30.35%` phish; `1,826` exact/normalized duplicates and `8` malformed rows removed; `0` URL/key cross-split overlap reported).
  - **Current Workspace Verification (`2026-12-03`):** `data/processed/{train,val,test}.csv` and `data/raw/` are **NOT PRESENT ON DISK** (excluded by [`.gitignore`](file:///f:/Projects/url-detection/.gitignore#L52-L53)). Only [`data/samples/sample_urls.csv`](file:///f:/Projects/url-detection/data/samples/sample_urls.csv) (`32` synthetic/curated demo URLs: `12` legit, `20` phishing) exists on disk, causing `tests/test_dataset_splits.py` to fail `2/2`.
  - **Domain-Level Leakage Check:** `prepare_dataset.py:197-215` checks raw URL and normalized URL overlap, **not** root-domain/registrable-domain grouping across splits. Because `data/processed/*.csv` are absent, domain-level overlap could not be measured.
  - **Class Imbalance Handling:** Stratified splitting (`~30.35%` phishing) + `BCEWithLogitsLoss(pos_weight = n_neg / n_pos = 2.29489)` in `train.py:322`.
- **Preprocessing Parity (Training vs. Inference):**
  - `build_vocab.py`, `train_static.py`, `extract_transformers.py`, `train.py`, and `explainability.py` all invoke `URLSanitizer(max_sequence_length=128, remove_stopwords=True)` with `get_token_strings(..., include_delimiters=False, pad=False)`.
  - Verified in [`vocab.json`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/vocab.json#L2-L10): `24,000` train URLs produced `57,036` token occurrences (**mean `2.38` tokens/URL**) and `2,598` kept vocab tokens (`min_freq=2`), confirming aggressive stopword (`www`, `http`, `https`, `com`, `html`, `php`, `index`, plus English stopwords) and delimiter stripping.
  - **Deviation Verdict:** Different dataset source and 4× smaller subset than the abstract's `121,966` URLs, plus processed splits missing on disk → **not an exact dataset reproduction** and **abstract dataset requirement remains unmet**.

---

## 8. Model Architecture Verification

Expected pipeline: `Raw URL → Preprocessing → Multiple Embeddings → Fusion Attention → 1D CNN → Classification`.

### 8.1 Traditional Embeddings

| Embedding | Implementation & Source | Configuration & Dimensions | Weight Availability on Disk | Active Inference Status |
|---|---|---|---|---|
| **Word2Vec** | Gensim `Word2Vec` ([`train_static.py:50-66`](file:///f:/Projects/url-detection/ml_pipeline/embeddings/train_static.py#L50-L66)) | Skip-Gram (`sg=1`, `window=5`, `min_count=2`, `negative=10`, `epochs=20`, `100d`). *Note: Abstract mentions CBOW/Skip-Gram; code uses Skip-Gram.* | **MISSING** (`word2vec.model` absent; `gensim` not installed) | **Blocked** (`ModuleNotFoundError` / `FileNotFoundError`) |
| **FastText** | Gensim `FastText` ([`train_static.py:69-88`](file:///f:/Projects/url-detection/ml_pipeline/embeddings/train_static.py#L69-L88)) | Skip-Gram (`sg=1`), char n-grams `3..6`, `bucket=50000`, `100d` | **MISSING** (`fasttext.model` absent; `gensim` not installed) | **Blocked** |
| **GloVe** | Custom PyTorch log-bilinear co-occurrence factorization ([`train_static.py:91-190`](file:///f:/Projects/url-detection/ml_pipeline/embeddings/train_static.py#L91-L190)) | Weighted least-squares (`window=5`, `x_max=100`, `alpha=0.75`, `80` epochs, `100d`) on `train.csv` vocab | **MISSING** (`glove_100d.npz` absent) | **Blocked** |

*Confirmation:* Hash-based/random placeholder methods (`_hash_token`, etc.) were genuinely deleted (`test_embeddings.py` / `test_teacher_models.py`).

### 8.2 Transformer Embeddings

| Model | Code Identifier | Dim & Projection | Weight / Cache Availability on Disk | Integration Status |
|---|---|---|---|---|
| **BERT** | `distilbert-base-uncased` (not full `bert-base`) | `768 → 43d` via train-only covariance PCA | `transformer_pca.npz` & `trans_*.npy` **MISSING** | Frozen feature extraction; blocked on disk |
| **RoBERTa** | `distilroberta-base` (not full `roberta-base`) | `768 → 43d` via train-only covariance PCA | `transformer_pca.npz` & `trans_*.npy` **MISSING** | Frozen feature extraction; blocked on disk |
| **GPT-2** | `distilgpt2` (not full `gpt2`) | `768 → 42d` via train-only covariance PCA | `transformer_pca.npz` & `trans_*.npy` **MISSING** | Frozen feature extraction; blocked on disk |
| **XLM-RoBERTa** | `xlm-roberta-base` (`ENABLE_XLMR_FOR_IDN=false`) | `768 → 128d` via seeded random QR orthonormal matrix (`_build_orthonormal_projection`) | Not cached; disabled by default | Implemented hook, disabled & unverified |

### 8.3 Fusion Attention

- **File:** [`ml_pipeline/models/fusion_attention.py`](file:///f:/Projects/url-detection/ml_pipeline/models/fusion_attention.py#L15-L83) (`FusionAttentionModule`).
- **Verification:** Concatenates `[300d + 128d] = 428d`, computes 4-head `Q, K, V` projections (`hidden_dim=128`, `head_dim=32`), scaled dot-product `(Q @ K^T) / sqrt(32)`, applies `key_padding_mask` (`-1e9`), `softmax`, weighted sum `V`, residual `LayerNorm(x + out_proj(context))`, and min-max normalized `[0, 1]` token weights (`0.0` at padded positions).
- **Connection to Classifier:** `fused` tensor directly feeds `conv1` of `TrackPhish1DCNN` ([`trackphish_1dcnn.py:85-93`](file:///f:/Projects/url-detection/ml_pipeline/models/trackphish_1dcnn.py#L85-L93)). Verified in PyTorch forward pass (`attn_pad_zero=True`). **Not** dummy/static weights in code — though live inference cannot run because trained `.pt` weights are missing on disk.
- **Explainability Separation:** [`explainability.py:102-174`](file:///f:/Projects/url-detection/ml_pipeline/training/explainability.py#L102-L174) stores raw model `attention_weight` separately from `rule_flagged` / `rule_reasons` overlays.

### 8.4 1D CNN Classifier

- **File:** [`ml_pipeline/models/trackphish_1dcnn.py`](file:///f:/Projects/url-detection/ml_pipeline/models/trackphish_1dcnn.py#L26-L152).
- **Architecture Comparison vs. Abstract:**
  - `Conv1d(428, 128, k=3, padding=1)` + ReLU → `Conv1d(128, 128, k=3, padding=1)` + ReLU → Global Max Pooling → `Linear(128, 256)` + ReLU → `Dropout(0.2)` → `Linear(256, 128)` + ReLU → `[optional concat aux(6)]` → `Linear(128 + aux_dim, 1)` logits (paired with `BCEWithLogitsLoss` in training and `torch.sigmoid` at inference — mathematically equivalent to Sigmoid output).
  - **Verified Parameter Counts (PyTorch):** `paper` (`aux_dim=0`) = **`500,613`** params; `enhanced` (`aux_dim=6`) = **`500,619`** params.
  - **Trained Weight Check:** **NOT LOADABLE ON DISK** (`trackphish_teacher_paper.pt` and `trackphish_teacher_enhanced.pt` are missing).

---

## 9. Enhancement Implementation Audit

### Enhancement 1: Path-Aware Sub-Domain Guard & Short-URL Unroller
- **Implementation:** [`free_host_analyzer.py`](file:///f:/Projects/url-detection/ml_pipeline/preprocessing/free_host_analyzer.py), [`lexical_entropy.py`](file:///f:/Projects/url-detection/ml_pipeline/preprocessing/lexical_entropy.py), [`decision.py`](file:///f:/Projects/url-detection/ml_pipeline/inference/decision.py).
- **Verified Capabilities:** `30` free-hosting roots (including `sites.google.com`, `docs.google.com`, `wixsite.com`, `wordpress.com`, `github.io`), `17` shorteners, subdomain/path/query brand & keyword extraction, and SSRF-safe `safe_expand_short_url()` (`HEAD`-only, `follow_redirects=False`, max 3 hops, 3.0 s timeout, `http`/`https` only, blocks private/loopback/link-local/reserved IPs at every hop via `_validate_url_ssrf`).
- **Offline Smoke Verification:** `https://paypal-verification.sites.google.com/view/secure-auth-login` → `fh_risk=0.92`, `guard_override` to `phishing`; `https://sites.google.com/view/my-portfolio-notes` → `fh_risk=0.35`, remains `legitimate`; `http://127.0.0.1/admin` → `blocked_ssrf:blocked_ip:127.0.0.1`; mocked `bit.ly` 301 → `expanded: true` to destination.
- **Offline Exception:** Short-URL expansion requires live DNS + HTTP `HEAD` requests when `ENABLE_SHORT_URL_EXPANSION=true` (conditional exception to zero-network operation; disabled in offline evaluation).

### Enhancement 2: Multilingual & IDN Homoglyph Defense
- **Implementation:** [`homoglyph_guard.py`](file:///f:/Projects/url-detection/ml_pipeline/preprocessing/homoglyph_guard.py) + [`transformer_embeddings.py:38-58,235-250`](file:///f:/Projects/url-detection/ml_pipeline/embeddings/transformer_embeddings.py#L38-L58).
- **Verified Capabilities:** Punycode `xn--` IDNA decoding, hostname-scoped script detection (`Cyrillic`, `Greek`, `Arabic`, `Hebrew`, `EastAsian`, `Latin`), confusable mapping (`HOMOGLYPH_MAP` + fullwidth Latin). Verified on `https://www.xn--pple-43d.com/login` (flagged Apple Punycode spoof), `https://pаypal.com/signin` (flagged Cyrillic `а`), and `https://例え.テスト/ホーム` (pure Japanese IDN NOT misflagged).
- **Gaps:** `HOMOGLYPH_MAP` maps Cyrillic/Greek/Latin-extended/fullwidth characters (Arabic/CJK rely on script-mixing detection rather than confusable tables); **`xlm-roberta-base`** (`ENABLE_XLMR_FOR_IDN`) defaults to `false`, uses an untrained random QR matrix (`_build_orthonormal_projection`) if enabled, and was not verified with live weights.

### Enhancement 3: Knowledge Distillation & ONNX Quantization
- **Implementation:** [`student_distiller.py`](file:///f:/Projects/url-detection/ml_pipeline/models/student_distiller.py) (`StudentTrackPhishTorch`, `DistillationLoss`, `DistillationManager`), [`distill.py`](file:///f:/Projects/url-detection/ml_pipeline/training/distill.py).
- **Distinction Check:**
  - *Genuine Knowledge Distillation:* Implemented in `distill.py` (`T=3.0`, `alpha=0.6` soft teacher logits + hard BCE loss) → **but `trackphish_student.pt` is missing on disk**.
  - *ONNX FP32 Export:* [`trackphish_student.onnx`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/onnx/trackphish_student.onnx) (`356,097 B`, `88,583` params) **exists on disk and passed `onnx.checker.check_model` + 50-run CPU forward benchmark (`0.171 ms` avg, `0.186 ms` p95)**.
  - *ONNX INT8 Quantization:* **Recovered & verified on disk** (`quantize_dynamic(..., QuantType.QUInt8)` generated [`trackphish_student_int8.onnx`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/onnx/trackphish_student_int8.onnx), `94,416 B` / `0.0900 MB`, `3.77×` smaller than FP32, `onnx.checker` passed, `0.0` prob diff on 10-sample batch check, `1.254 ms` avg CPU forward).
- **Sub-50 ms Latency Target & Independent Edge Bottleneck Investigation (Phase 3):** **NOT ACHIEVED END-TO-END.** Stage-by-stage CPU profiling (`50` runs after `10` warmup) reveals:
  - *Runnable Stages on Disk (`~1.87 ms` total):* `URLSanitizer` (`0.066 ms`) + Guards (`0.534 ms`) + `make_url_decision` (`0.016 ms`) + `redact_url_for_storage` (`0.032 ms`) + FP32 ONNX (`0.257 ms` avg, `0.416 ms` p95) / INT8 ONNX (`1.254 ms` avg, `1.376 ms` p95).
  - *True Bottleneck (`3,577.4 ms`, `99.5%` of `3,593–3,607 ms` E2E in `distillation_benchmark.json`):* Sequential loading and inference of 3 frozen Transformers (`distilbert-base-uncased` + `distilroberta-base` + `distilgpt2` + PCA) plus `6.70 ms` static embeddings.
  - *Why Student Is Not Independent:* `StudentTrackPhishTorch` takes `[B, 128, 428]` = `[300d static + 128d teacher-side Transformer PCA]`, so it **still requires the teacher's Transformer pipeline at inference time**, and [`inference_service.py:71-76`](file:///f:/Projects/url-detection/backend/services/inference_service.py#L71-L76) runs `explainability_engine.explain_url()` (including Teacher) even in `onnx_student` mode.
  - *Recommended CPU-Friendly Architecture:* Distill soft logits from the 428d Teacher into a **standalone raw-ID Student** (internal learned token/char-ngram embedding + `Conv1D` + `6-dim aux` exported as one self-contained ONNX graph) to achieve true `<5 ms` E2E CPU & browser-edge inference without Transformers at runtime.

### Enhancement 4: Chrome Extension & Explainable SOC Dashboard
- **Chrome Extension ([`chrome_extension/`](file:///f:/Projects/url-detection/chrome_extension/manifest.json)):** Least-privilege MV3 (`activeTab`, `storage`, explicit localhost/Render hosts; no `<all_urls>` or `content_scripts`). Popup sends `POST /api/v1/scan` to FastAPI backend (does **not** run local browser-edge ONNX inference), updates badge (`WARN`/`OK`), and shows `Backend unreachable — cannot scan` offline (no fake predictions). No automatic real-time page navigation interception.
- **Dashboard & Backend ([`backend/`](file:///f:/Projects/url-detection/backend/main.py), [`frontend/`](file:///f:/Projects/url-detection/frontend/src/App.jsx)):** React UI separates trained Fusion Attention weights from `[RULE]` overlays (`TokenHeatmapView.jsx`), shows dual Plain-English / Technical Forensics (`PhishingReasonCard.jsx`), and separates measured metrics from `IEEE Paper (Reported)` (`DashboardPage.jsx`). Note: attention heatmaps and REST UI exist in the base paper; our genuine additions are the MV3 extension, MongoDB telemetry/feedback, batch CSV scanning, query-string redaction, and separated `[RULE]` overlays.

---

## 10. Base Paper versus Project Performance Comparison

> **Comparability Warning:** Every "Our Reported Result" below comes from saved [`metrics.json`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/reports/metrics.json) and [`distillation_benchmark.json`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/reports/distillation_benchmark.json) generated on `2026-12-01`/`2026-12-03` on a `3,000`-URL held-out split of **UCI PhiUSIIL** (`24k/3k/3k` subset). They could **not** be re-computed live during this audit because `data/processed/test.csv` and `.pt`/`_int8.onnx` artifacts are missing on disk. Comparisons against the IEEE paper (`121,966` URLs from PhishTank/OpenPhish/Alexa/Common Crawl) are **`NOT COMPARABLE`** due to different datasets, split sizes, hardware, and tokenization effects.

| Metric | IEEE Result (Paper) | Our Saved Result (Enhanced Teacher) | Our Saved Result (Distilled Student FP32 / INT8) | Improvement / Decline vs. IEEE | Comparison Validity | Evidence |
|---|---:|---:|---:|---|---|---|
| **Accuracy** | `95.41%` *(98.55% D1)* | `89.97%` *(Paper var: 89.63%)* | `90.53%` / `90.43%` | `-5.44%` / `-4.98%` | `NOT COMPARABLE` | `metrics.json`, `distillation_benchmark.json` |
| **Precision** | `94.40%` *(Table V)* | `90.45%` *(w/ guards: 90.24%)* | `91.52%` / `91.94%` | `-3.95%` / `-2.46%` | `NOT COMPARABLE` | `metrics.json`, `distillation_benchmark.json` |
| **Recall (TPR)** | `94.88%` | `74.86%` *(w/ guards: 75.08%)* | `75.85%` / `75.08%` | `-20.02%` / `-19.80%` | `NOT COMPARABLE` | `metrics.json`, `distillation_benchmark.json` |
| **F1-Score** | `93.10%` *(flagged: 94.64% from P/R)* | `81.92%` *(w/ guards: 81.97%)* | `82.95%` / `82.66%` | `-11.18%` / `-10.44%` | `NOT COMPARABLE` | `metrics.json`, `distillation_benchmark.json` |
| **FPR** | `1.44%` | `3.45%` *(w/ guards: 3.54%)* | `3.06%` / `2.87%` | `+2.01%` / `+1.43%` (worse) | `NOT COMPARABLE` | `metrics.json`, `distillation_benchmark.json` |
| **FNR** | `5.12%` *(derived 1−Rec)* | `25.14%` *(w/ guards: 24.92%)* | `24.15%` / `24.92%` | `+20.02%` / `+19.80%` (worse) | `NOT COMPARABLE` | Recomputed from saved CM |
| **ROC-AUC / PR-AUC** | Not reported | `0.9253` / Not computed | `0.9264` / `0.9209` / PR-AUC N/A | N/A | `NOT COMPARABLE` | `metrics.json` |
| **Model Size** | `12 MB` | `1.9173 MB` (reported) | `0.3396 MB` *(verified)* / `0.0902 MB` *(reported)* | `-84%` to `-99.2%` smaller | `APPROXIMATE` | `trackphish_student.onnx` verified `356,097 B` |
| **Parameter Count** | `3.2 million` | `500,619` *(verified in PyTorch)* | `88,583` *(verified in ONNX/PyTorch)* | `-84.4%` / `-97.2%` fewer | `DIRECTLY COMPARABLE` (code) | Verified via `torch` & `onnx` |
| **Single-URL Latency** | `550 ms` (E2E REST, Xeon) | `14.59 ms` model / `3,597.96 ms` E2E | `0.171 ms` *(live FP32 model-only)*; `2.40–4.01 ms` model / `3,593–3,607 ms` E2E *(saved)* | Model-only faster; **E2E ~6.5× slower** on CPU | `NOT COMPARABLE` (diff CPU/cache) | Live ONNX probe + `distillation_benchmark.json` |

*Confusion Matrix Arithmetic Verification:* Recomputing Acc, Prec, Rec, F1, and FPR from all saved confusion matrices (`n=3,000`: `2,089` legit, `911` phish) in `metrics.json` and `distillation_benchmark.json` matches every reported value to 4 decimal places (`Paper Teacher`: TN `2008`, FP `81`, FN `230`, TP `681`; `Enhanced Teacher`: TN `2017`, FP `72`, FN `229`, TP `682`; `Enhanced+Guards`: TN `2015`, FP `74`, FN `227`, TP `684`; `INT8 Student`: TN `2029`, FP `60`, FN `227`, TP `684`; `TF-IDF+LR`: TN `2089`, FP `0`, FN `7`, TP `904`).

---

## 11. Baseline and Ablation Study Results

- **IEEE Paper Benchmarks vs. Our Project:**
  - Paper baselines/ablations (`Traditional+CNN` `91.19%`, `Traditional+Attn+CNN` `92.16%`, `Transformer+CNN` `90.98%`, `Transformer+Attn+CNN` `94.28%`, `Combined+CNN` `93.38%`, `Combined+Attn+CNN` `95.41%`, plus `LSTM`/`RNN` and `W1–W5` external benchmarks) are **largely missing** from our project.
  - **What Exists Locally (Saved Reports Only):**
    1. `TF-IDF Char N-grams (3–5) + Logistic Regression` (`metrics.json`): `99.77%` Acc, `100.00%` Prec, `99.23%` Rec, `99.61%` F1, `0.00%` FPR, `0.9988` AUC.
       - *Phase 3 Investigation — Why TF-IDF Outperforms Neural Models (`99.77%` vs `89.63–90.53%`):* Inspecting [`vocab.json`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/vocab.json), [`url_sanitizer.py`](file:///f:/Projects/url-detection/ml_pipeline/preprocessing/url_sanitizer.py), and [`evaluate.py:120-128`](file:///f:/Projects/url-detection/ml_pipeline/training/evaluate.py#L120-L128) confirms all models used identical test splits and train-only feature fitting, **but** `URLSanitizer` strips `https`, `http`, `www`, `com`, `html`, `php`, `index`, English stopwords, and all delimiters—collapsing `24,000` train URLs to **`2.38` mean tokens/URL** (`57,036` kept tokens; `https://www.google.com/` → `['google']`; `2,598` kept vocab tokens at `min_freq=2` out of `30,013` unique). Conversely, `TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5))` inspects the **unstripped raw URL**, capturing PhiUSIIL surface priors (`https://www.`, `.com`, punctuation, and domain-level overlap not grouped during URL-key deduplication).
    2. `Paper Teacher (aux_dim=0)` vs. `Enhanced Teacher (aux_dim=6)`: `89.63%` → `89.97%` Acc (`+0.34%`), `81.41%` → `81.92%` F1 (`+0.51%`), `3.88%` → `3.45%` FPR (`-0.43%`).
    3. `Enhanced Teacher` vs. `Enhanced Teacher + Offline Guards`: `89.97%` → `89.97%` Acc, `81.92%` → `81.97%` F1 (`4` overrides: `+2` TP, `+2` FP).
    4. `Teacher` → `Distilled Student PyTorch/ONNX FP32` → `ONNX INT8`: `89.97%` → `90.53%` → `90.43%` Acc (`81.92%` → `82.95%` → `82.66%` F1).
- **Missing Minimum Ablations:** No `LSTM`, `RNN`, `Traditional-only`, `Transformer-only`, `No-Attention`, `No-Path-Guard`, or `No-IDN-Guard` ablation runs exist.

---

## 12. Novelty and Project Contributions

| Enhancement | Base Paper Limitation | Our Solution | Verified Benefit | Evidence | Status |
|---|---|---|---|---|---|
| **6-Dim Aux Risk Branch + Unified Decision Layer** | URL-only embeddings ignore explicit structural/adversarial cues | `aux_dim=6` dense concat + `make_url_decision()` explicit override labeling | Saved `+0.34%` Acc / `+0.51%` F1 (Teacher); catches raw IP & Punycode | `trackphish_1dcnn.py`, `decision.py`, `metrics.json` | **Code verified; checkpoints missing** |
| **Path-Aware Free-Host & SSRF Short-URL Guard** | Misclassifies free hosting (`sites.google.com`, `wix`) & shorteners | Isolates 30 free hosts, 17 shorteners, token-boundary brand match, SSRF-safe `HEAD` unroller | Correctly flags `sites.google.com` phish vs legit; blocks `127.0.0.1` SSRF | `free_host_analyzer.py`, offline smoke test | **Operational & verified** |
| **Multilingual IDN & Homoglyph Guard (+ XLM-R Hook)** | English-only lexical blindness to Cyrillic/Arabic/CJK homoglyphs | Punycode `xn--` decode, hostname script mixing, confusable map (`HOMOGLYPH_MAP`) | Catches `pаypal.com` / `xn--pple-43d.com`; spares legitimate Japanese IDN | `homoglyph_guard.py`, offline smoke test | **Guard verified; XLM-R disabled/partial** |
| **Knowledge Distillation + ONNX Export/INT8** | Heavy model (`12 MB`, `3.2M` params, `550 ms` server) | `StudentTrackPhishTorch` (`88.6k` params) + `DistillationLoss` + FP32/INT8 ONNX | FP32 ONNX `356 KB`, `0.171 ms` model forward verified; E2E remains `~3.6 s` | `student_distiller.py`, `trackphish_student.onnx` | **FP32 verified; `.pt`/INT8 missing on disk** |
| **MV3 Extension + SOC Dashboard + Query-Redacted DB** | Basic server UI only (no extension, feedback, or PII redaction) | MV3 extension + React dual-forensic UI + `[RULE]` overlay + SHA-256 query redaction | Privacy redaction verified; full stack blocked on `gensim`/missing artifacts | `backend/`, `frontend/`, `chrome_extension/` | **Partially verified; runtime blocked** |

*Category Classification:* Detection accuracy (`6-dim aux` + distillation regularization), Robustness (`FreeHostAnalyzer` + SSRF-safe shortener unroller + `make_url_decision`), Multilingual security (`HomoglyphGuard`), Computational efficiency (Student ONNX model-only forward), Explainability (Dual plain-English/RFC cards + separated `[RULE]` overlay), Deployment/usability (MV3 extension + Batch CSV + Feedback + Query redaction — **extra features beyond abstract**).

---

## 13. Backend Audit

- **Endpoints & Schemas ([`backend/routers/*`](file:///f:/Projects/url-detection/backend/routers/scan.py), [`backend/schemas/url_scan.py`](file:///f:/Projects/url-detection/backend/schemas/url_scan.py)):** `/health`, `/api/v1/scan` (POST/GET), `/api/v1/batch` (+ `/scan`, `/upload-csv`, `/export-csv`), `/api/v1/analytics` (+ `/overview`, `/benchmarks`), `/api/v1/logs`, `/api/v1/feedback` (POST/GET).
- **Live `uvicorn` Verification (Post-Recovery):**
  - `backend.main` imports cleanly and boots `uvicorn backend.main:app --host 127.0.0.1 --port 8019` (`200` on `/`, `/health`, `/api/v1/analytics`, `/api/v1/analytics/benchmarks`, `/api/v1/logs`, `/api/v1/feedback` POST & GET).
  - `/health` reports `student_int8_loaded: true` (`trackphish_student_int8.onnx`), `models_warmed_up: false`, and explicit `warmup_error` for missing `word2vec.model`.
  - Invalid URLs (`javascript:alert(1)`) return HTTP `400`; `/api/v1/scan` in both `teacher_attention` and `onnx_student` modes fails loudly with HTTP `503` (zero fake fallback predictions).
  - Security fixes applied: scrubbed hardcoded Atlas credentials ([`config.py`](file:///f:/Projects/url-detection/backend/core/config.py)), removed `"*"` CORS wildcard ([`main.py`](file:///f:/Projects/url-detection/backend/main.py)), escaped `$regex` ([`db.py`](file:///f:/Projects/url-detection/backend/core/db.py#L211)).
- **Remaining Backend Issue:** `onnx_student` mode ([`inference_service.py:71-76`](file:///f:/Projects/url-detection/backend/services/inference_service.py#L71-L76)) still invokes `explainability_engine.explain_url()` (Teacher + Transformers) before ONNX Student.

---

## 14. Frontend Audit

- **Pages & Components ([`frontend/src/`](file:///f:/Projects/url-detection/frontend/src/App.jsx)):** `DashboardPage.jsx`, `UrlScannerCard.jsx`, `PhishingReasonCard.jsx`, `TokenHeatmapView.jsx`, `RiskBreakdownCard.jsx`, `BatchScannerPanel.jsx`, `AuditLogsPage.jsx`, `FeedbackModal.jsx`, `trackphishApi.js`.
- **Build & Serving Verification (Post-Recovery):** `npm.cmd --prefix frontend install --no-audit --no-fund` installed 23 packages, `npm.cmd --prefix frontend run build` succeeded in `798 ms` (`dist/index.html`, `36.89 kB` CSS, `243.38 kB` JS), and FastAPI served `/` with HTTP `200`.
- **Static Findings:** Separates `Ours (Measured)` from `IEEE Paper (Reported)` and trained attention from `[RULE]` overlay; minor cleanup items remain (`BatchScannerPanel.jsx:62-90` client-side CSV lacks escaping/uses `data:` URI instead of `/export-csv`; `FeedbackModal.jsx:24` sends unused `feedback_type`).
- **Live Browser Limitation:** Chrome DevTools MCP `list_pages` timed out (`1m`) waiting for host Chrome remote-debugging approval; interactive click-through across all pages could not be completed in live Chrome.

---

## 15. Browser Extension Audit

- **Files ([`chrome_extension/`](file:///f:/Projects/url-detection/chrome_extension/manifest.json)):** `manifest.json` (MV3), `popup.html`, `popup.js`, `background.js`.
- **Findings:** Permissions restricted to `activeTab`, `storage`, and explicit hosts (`localhost:8000`, `127.0.0.1:8000`, Render URL); no `<all_urls>` or `content_scripts`; offline error renders `"Backend unreachable — cannot scan"` rather than fabricated verdicts.
- **Architecture Clarification & Gap:** Extension performs **remote backend REST inference**, **not** browser-local ONNX edge inference; badge updates only on manual popup scan (no automatic real-time navigation interception); live Chrome popup test blocked by host DevTools connection timeout.

---

## 16. MongoDB Integration Audit

- **File:** [`backend/core/db.py`](file:///f:/Projects/url-detection/backend/core/db.py).
- **Verified Features:**
  - `redact_url_for_storage()` replaces query values with `sha256_<8hex>` and masks passwords; verified live via `POST /api/v1/feedback` + `GET /api/v1/feedback` (`https://www.google.com/?tok=sha256_fcf730b6`, `query_redacted: true`).
  - Empty/unconfigured `MONGODB_URI` cleanly activates `in_memory_buffer` (`using_in_memory_fallback: true` on `/health`).
  - `$regex` search input now escaped via `re.escape(search)` ([`db.py:211`](file:///f:/Projects/url-detection/backend/core/db.py#L211)).
- **Security & Live Status:** Hardcoded credentials removed from all 4 config files, **but commits `f0143c7`–`a7b25eb` in Git history still contain the old password — Atlas password rotation is required**. Live Atlas persistence remains pending valid user credentials/network.

---

## 17. End-to-End Verification Results

Executed after Phase 1–2 fixes (`2026-12-03`):

| Test Case / Check | Expected Behavior | Actual Behavior | Status | Evidence |
|---|---|---|---|---|
| **Full Pytest Suite (`pytest -v`)** | Clean collection; pass non-missing-artifact tests | **39 collected, 0 collection errors: `29 passed, 10 failed`** (all 10 failures strictly due to missing `data/processed/*.csv`, embeddings, `.pt` checkpoints) | **29/39 PASSED** | `pytest -v` (outside sandbox) |
| **Live FastAPI (`uvicorn` on `:8019`)** | Startup, `/`, `/health`, `/analytics`, `/benchmarks`, `/logs`, `/feedback`, `400`, `503` | All non-ML routes returned `200`; `javascript:` returned `400`; `/scan` returned `503` (missing `word2vec.model`); feedback query redacted | **PASSED** | Live `httpx` probe |
| **Frontend Build (`vite build`)** | Clean production bundle | `40` modules transformed, built in `798 ms` (`dist/index.html` + assets), served `200` at `/` | **PASSED (build)** | `npm.cmd run build` |
| **ONNX FP32 & Recovered INT8 Forward** | Valid graphs, `<50 ms` model forward | FP32 (`356,097 B`) `0.257 ms` avg (`0.416 ms` p95); INT8 (`94,416 B`) `1.254 ms` avg (`1.376 ms` p95), `0.0` prob diff | **PASSED (model-only)** | 50-run CPU probe |
| **PyTorch Models Forward** | Valid `[B, 1]` logits & `[B, 128]` masked attn | `TrackPhish1DCNN(0/6)`, `StudentTrackPhishTorch`, `DistillationLoss` succeeded (`attn_pad_zero=True`) | **PASSED (untrained)** | Inline PyTorch probe |
| **13 URL Preprocessing & Guard Fixtures** | Legit, phish, subdomain, free-host phish/legit, mocked shortener, Punycode, Cyrillic, Japanese IDN, long URL, empty/malformed | All 13 offline/mocked fixtures behaved as expected (`127.0.0.1` SSRF blocked; mocked `bit.ly` expanded 1 hop) | **PASSED (guards/prep)** | Offline smoke harness |
| **Live Browser UI & Chrome Extension** | Render all React pages & extension popup in Chrome | Chrome DevTools MCP timed out waiting for host remote-debugging approval | **NOT VERIFIED** | Browser subagent report |
| **Live `/api/v1/scan` & Atlas DB** | Real ML inference + live Atlas persistence | Blocked by missing `.csv`/embeddings/`.pt` and unconfigured/offline Atlas | **BLOCKED / PENDING** | `503` & `in_memory_buffer` |

---

## 18. Code Quality and Security Findings

| Severity | Finding | Status After Phase 1–2 | Location |
|---|---|---|---|
| **Critical** | **Hardcoded MongoDB Atlas credentials** in default configs | **FIXED in working tree** *(Git history `f0143c7`–`a7b25eb` still exposed → **rotate Atlas password**)* | `backend/core/config.py`, `render.yaml`, `docker-compose.yml`, `.env.example` |
| **Critical** | **Dependency mismatch (`gensim` missing / `requirements.txt` incomplete)** | **FIXED** (`gensim==4.4.0` installed; `requirements.txt`, `Dockerfile`, `render.yaml` updated; lazy embedder props) | `requirements.txt`, `backend/Dockerfile`, `render.yaml`, `explainability.py` |
| **High** | **Missing gitignored runtime artifacts** (`data/processed/*.csv`, `*.pt`, `embeddings/*`, `cache/*`) | **PARTIALLY RECOVERED** (`trackphish_student_int8.onnx` recovered; `.csv`/embeddings/`.pt` unrecoverable from Git/disk) | `.gitignore`, `ml_pipeline/artifacts/` |
| **High** | **Unresolved Git merge conflict markers** in audit report | **FIXED** (`PROJECT_AUDIT_REPORT.md` resolved cleanly) | `audit-reports/PROJECT_AUDIT_REPORT.md` |
| **Medium** | **Unescaped MongoDB `$regex` search** & **permissive CORS `"*"`** | **FIXED** (`re.escape(search)` added; `"*"` removed with explicit regex for extensions/Vercel) | `backend/core/db.py:211`, `backend/main.py:44`, `backend/core/config.py:17` |
| **Medium** | **`onnx_student` still routes through Teacher + Transformers** (`~3.6 s` E2E, not independent edge model) | **OPEN (architectural)** | `backend/services/inference_service.py:71-76`, `student_distiller.py` |
| **Low** | `BatchScannerPanel` client CSV lacks escaping; `FeedbackModal` sends unused `feedback_type` | **OPEN (minor)** | `BatchScannerPanel.jsx:62-90`, `FeedbackModal.jsx:24` |

---

## 19. Missing and Partially Implemented Features & Phase 4 Classification

### Inventory of Unrecoverable Artifacts Still Missing on Disk
| Artifact | Expected Path | Generation Command | Compute & Time Estimate |
|---|---|---|---|
| Processed PhiUSIIL Splits | `data/processed/{train,val,test}.csv` | `python -m ml_pipeline.data.prepare_dataset --target-total 30000 --seed 42` | CPU + network (~1–2 min) |
| Static Embeddings (`100d` × 3) | `ml_pipeline/artifacts/embeddings/{word2vec.model,fasttext.model,glove_100d.npz}` | `python -m ml_pipeline.embeddings.train_static` | CPU (~5–10 min) |
| Transformer PCA & Caches | `embeddings/transformer_pca.npz`, `cache/trans_{train,val,test}.npy` | Run [`colab_extract_transformers.ipynb`](file:///f:/Projects/url-detection/colab_extract_transformers.ipynb) on Colab GPU (or CPU subset) | **Colab T4 GPU (~20–30 min)**; CPU (~4–6 hrs) |
| Trained Teacher Checkpoints | `checkpoints/trackphish_teacher_{paper,enhanced}.pt` | `python -m ml_pipeline.training.train --epochs 10 --batch-size 64 --patience 3` | CPU (~1.5–2 hrs; `training_history.json` recorded `6,396 s`) or GPU (~5 min) |
| PyTorch Student Checkpoint | `checkpoints/trackphish_student.pt` | `python -m ml_pipeline.training.distill --epochs 12 --batch-size 64` | CPU (~20–30 min) |

### Phase 4 — Remaining Abstract Compliance Classification
1. **Can be completed immediately using existing artifacts:**
   - INT8 ONNX quantization (`trackphish_student_int8.onnx` **already recovered** from FP32 ONNX!).
   - Verification of `frontend/dist` + `chrome_extension` popup in Chrome once remote debugging is allowed.
2. **Requires lightweight CPU training (once splits/caches restored):**
   - **LSTM & RNN comparisons + Single-embedding ablations (`R10`):** Train `LSTM`, `RNN`, `Static-Only`, and `Transformer-Only` baselines on cached `[N, 128, 428]` tensors (~1–2 hrs CPU).
   - **Independent lightweight student (`<50 ms` E2E) & browser-local ONNX (`R15`, `R16`):** Train a standalone raw-token/char-ID student distilled from Teacher soft logits, export single end-to-end ONNX (`<5 ms` CPU), and run in Chrome extension via `onnxruntime-web` (~3–5 hrs CPU).
3. **Requires GPU or Google Colab:**
   - **Regenerating 30k Transformer caches (`R05`):** Running DistilBERT/DistilRoBERTa/DistilGPT-2 (or full BERT/RoBERTa/GPT-2) across 30,000 URLs (`colab_extract_transformers.ipynb`, ~20–30 min on T4 GPU).
   - **Genuine XLM-RoBERTa integration (`R14`):** Extracting/fitting PCA for `xlm-roberta-base` across multilingual/IDN URLs (Colab GPU recommended).
4. **Requires additional datasets:**
   - **Exact 121,966-URL dataset alignment (`R08`):** Downloading/compiling 84,955 legit + 37,011 phishing URLs (or scaling `prepare_dataset.py --target-total 121966` on PhiUSIIL, noting source differs from Alexa/PhishTank).
   - **External benchmark `D1` `98.55%` (`R10`):** Obtaining the public benchmark dataset (`Sahingoz` / `D1`) and evaluating on it.
5. **Optional beyond final-year B.Tech project requirements:**
   - Fine-tuning full-size BERT/RoBERTa/GPT-2 jointly end-to-end (vs. frozen distilled PCA) and active-learning retraining from analyst feedback.

---

## 20. Completion Percentage and Scoring Methodology

**Scoring Rubric:** `IMPLEMENTED AND VERIFIED = 1.0` | `IMPLEMENTED BUT NOT VERIFIED = 0.5` | `PARTIALLY IMPLEMENTED = 0.5` | `NOT IMPLEMENTED = 0.0` | `INCORRECTLY IMPLEMENTED = 0.0`.

| Category | Weight | Strict Verified % | Estimated Impl. % | Basis (Post-Recovery) |
|---|---:|---:|---:|---|
| **Core ML Functionality** | `20%` | `16.7%` | `58.3%` | Preprocessing `1.0`; W2V/FT/GloVe `0.5` (`gensim` fixed, files missing); Transformers `0.5`; Attention `0.5`; 1D CNN `0.5`; Training `0.5` |
| **Base Paper Methodology Reproduction** | `15%` | `6.7%` | `50.0%` | 15-component matrix: `1` Full (`1.0`), `13` Partial/Missing artifacts (`0.5`), `1` Not reproduced (`0.0`) |
| **Proposed Enhancements (4 Extensions)** | `15%` | `42.9%` | `71.4%` | E1a `1.0`, E1b `1.0`, E2a `1.0`, E2b `0.5`, E3 `0.5` (INT8 recovered, E2E >50ms), E4a `0.5`, E4b `0.5` |
| **Model Evaluation & Validation** | `10%` | `0.0%` | `25.0%` | Saved `metrics.json` & TF-IDF baseline (`0.5` each / 4 sub-items); LSTM/RNN/D1 (`0.0`); live re-eval (`0.0`) |
| **Backend Development** | `10%` | `50.0%` | `75.0%` | Validation `1.0`, Deps/Startup/Errors `1.0`, Routers/Schemas `0.5`, ML `/scan` blocked (`0.5`) |
| **End-to-End Functionality** | `10%` | `0.0%` | `50.0%` | Non-ML API + INT8 ONNX + offline guards verified (`0.5`); live ML `/scan` blocked on missing artifacts (`0.5`/`0.0`) |
| **Frontend Development** | `5%` | `0.0%` | `50.0%` | `vite build` succeeded & served `200` (`0.5`); live Chrome DevTools click-through pending |
| **Chrome Extension** | `5%` | `0.0%` | `33.3%` | MV3 popup (`0.5`), REST call (`0.5`), browser-edge inference & auto-block (`0.0`) |
| **Database Integration (MongoDB)** | `4%` | `66.7%` | `66.7%` | SHA-256 redaction verified live (`1.0`), Fallback/Regex/Secrets fixed (`1.0`), Live Atlas pending (`0.0`) |
| **Documentation** | `6%` | `100.0%` | `100.0%` | `README`/`RESULTS`/`DATASET_CARD` + resolved `PROJECT_AUDIT_REPORT.md` |
| **Weighted Overall Total** | **`100%`** | **`24.4%`** | **`57.7%`** | Up from `18.1%` strict / `53.2%` estimated before recovery |
| **Abstract Compliance (`R01`–`R20`)** | *(standalone)* | **`30.0%`** (`6/20`) | **`62.5%`** (`12.5/20`) | `6` Verified (`1.0`), `1` Impl-Unverified (`0.5`), `12` Partial (`0.5`), `1` Missing (`0.0`), `0` Incorrect |
| **Final Submission Readiness** | *(gate)* | **`0.0%`** | **`NOT READY`** | Blocked on missing dataset splits, static embeddings, transformer caches, `.pt` checkpoints, and baselines |

---

## 21. Optimized Remaining Implementation Plan

| Task | Priority | Reason | Recommended Solution | Estimated Time | GPU Required? | Dependencies |
|---|---|---|---|---|---|---|
| **1. Rotate exposed MongoDB Atlas password** | **P0** | Old credentials remain in Git history commits `f0143c7`–`a7b25eb` | Rotate password in MongoDB Atlas UI and configure `.env` locally (never commit `.env`) | 10 min | No | Atlas account |
| **2. Restore or regenerate dataset, embeddings & `.pt` checkpoints** | **P0** | Required for `/api/v1/scan`, `/batch`, and remaining 10 `pytest` cases | Copy backed-up `data/processed/` & `ml_pipeline/artifacts/` OR run `prepare_dataset.py` → `build_vocab.py` → `train_static.py` → `colab_extract_transformers.ipynb` → `train.py` → `evaluate.py` → `distill.py` | 15 min (restore) / ~3–4 hrs (regen) | Yes (Colab T4 for 30k transformers) | UCI PhiUSIIL / Colab |
| **3. Add LSTM, RNN & single-embedding ablation runs** | **P1** | Explicitly promised in abstract (`R10`) | Add lightweight PyTorch `LSTM`, `RNN`, `Static-Only`, `Transformer-Only` evaluation in `evaluate.py` on cached `30k` embeddings | 2–3 hrs | No (CPU on cached `.npy`) | Task 2 |
| **4. Live Chrome browser verification of UI & MV3 extension** | **P1** | Verify every React page & extension popup interactively | Start `uvicorn`, enable Chrome remote debugging / load unpacked `chrome_extension`, verify all tabs & 0 console errors | 20 min | No | Task 2 |
| **5. Independent raw-ID Student (`<50 ms` E2E) + `onnxruntime-web`** | **P1** | Current student depends on `3.6 s` Transformer extraction (`R15`, `R16`) | Distill Teacher soft logits into standalone raw-token/char-ID student ONNX (`<5 ms` E2E) & load in extension | 4–6 hrs | No (CPU) | Task 2 |
| **6. Enable/verify XLM-R IDN path & minor UI fixes** | **P2** | Back multilingual XLM-R claim (`R14`) & fix CSV escaping in `BatchScannerPanel` | Run small XLM-R PCA fit on IDN samples; route CSV export through `/api/v1/batch/export-csv` | 2 hrs | Optional | Task 2 |
| **7. Optional 121,966-URL + external D1 benchmark** | **P3** | Exact scale/benchmark parity with IEEE paper (`R08`, `R10`) | Assemble ~122k URL corpus + Sahingoz D1 benchmark on Colab | 1–2 days | Yes (Colab GPU) | External URL datasets |

---

## 22. Estimated Time and Computational Requirements

- **Is GPU / Google Colab genuinely necessary?** **Yes, if regenerating the `30,000`-URL contextual Transformer caches (`trans_{train,val,test}.npy`) from scratch** (`colab_extract_transformers.ipynb` takes ~20–30 min on T4 GPU vs ~4–6 hrs on CPU). **No** if restoring previously generated backups or running backend/ONNX/lightweight baselines.
- **Minimum Estimated Time for Full Abstract Completion:**
  - **Core working demo (if backups exist + rotate password + live UI test):** **~45 minutes**.
  - **Full abstract alignment from scratch (regen data/embeddings/checkpoints + LSTM/RNN/single-embedding ablations + standalone `<50 ms` raw-ID student + live verification):** **~8–12 hours** (including ~30 min Colab T4 extraction).

---

## 23. Final Submission Readiness Verdict

### Verdict: **`IN PROGRESS — PHASE 1 COMPLETE, PHASE 2 COLAB HANDOFF READY`** *(was `NOT READY FOR SUBMISSION` prior to Phase 1)*

Dependency, security, configuration, frontend build, INT8 ONNX recovery, **Phase 1 dataset/benchmark generation (`30,000 + 3,739` URLs)**, **dual-track `Word2Vec`/`FastText`/`GloVe` static embeddings (`paper` + `enhanced`)**, **`colab_extract_transformers.ipynb` preparation**, and **Phases 4–6 scaffolding (`raw_student.py`, `baselines.py`, `distill_standalone.py`, `run_ablations.py`, `raw_url_encoder.js`)** are complete and verified (`21/21` targeted Phase 1 + sanitizer/guard/evaluation `pytest` cases passing). Full submission awaits running Phase 2 Colab T4 extraction (`trackphish_colab_artifacts.zip`), training Phase 3–5 teachers/students/ablations locally on cached tensors, rotating the historical MongoDB password, and completing live Chrome/backend QA.

---

## 24. Evidence References and Verification Commands

Commands executed after Phase 1–2 recovery fixes (`2026-12-03`) & Phase 1 local execution (`2026-12-04`):
1. `python -m pip install "gensim>=4.3.3,<4.5.0" --no-deps` → installed `gensim-4.4.0` cleanly without upgrading `numpy==1.26.4` or `scipy==1.15.3`.
2. `DistillationManager().quantize_student_to_int8()` → generated [`trackphish_student_int8.onnx`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/onnx/trackphish_student_int8.onnx) (`94,416 B`) from [`trackphish_student.onnx`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/onnx/trackphish_student.onnx) (`356,097 B`), `onnx.checker` passed.
3. `python -m pytest -v` (with `BypassSandbox: true`, `2026-12-03`) → **`39` collected (`0` collection errors): `29 passed, 10 failed`** (before Phase 1 datasets/embeddings were generated).
4. Live `uvicorn backend.main:app --port 8019` probe (`httpx`) → `200` on `/`, `/health`, `/api/v1/analytics`, `/api/v1/analytics/benchmarks`, `/api/v1/logs`, `/api/v1/feedback`; `400` on `javascript:alert(1)`; `503` on `/api/v1/scan` (`teacher_attention` & `onnx_student`).
5. `npm.cmd --prefix frontend install --no-audit --no-fund` + `npm.cmd --prefix frontend run build` → `vite build` succeeded in `798 ms` (`dist/`).
6. Stage-by-stage CPU latency micro-benchmark (`50` runs, `10` warmup) → preprocessing `0.066 ms`, guards `0.534 ms`, decision `0.016 ms`, redaction `0.032 ms`, FP32 ONNX `0.257 ms` (`p95=0.416 ms`), INT8 ONNX `1.254 ms` (`p95=1.376 ms`).
7. Git secret scan (`git grep -l`) → confirmed old Atlas password appears in commits `f0143c7`–`a7b25eb`; `Select-String` across working tree confirmed **zero** remaining hardcoded credentials or merge conflict markers outside historical documentation references.
8. `python -m ml_pipeline.data.prepare_dataset --target-total 30000 --seed 42` (`2026-12-04`) → generated `train.csv` (`24,000`), `val.csv` (`3,000`), `test.csv` (`3,000`), `external_benchmark.csv` (`3,739`) with `0` URL leakage across splits and `0` PhiUSIIL overlap.
9. `python -m ml_pipeline.preprocessing.build_vocab` & `python -m ml_pipeline.embeddings.train_static` (both `paper` and `enhanced`) → generated `vocab.json` (`2,624`), `vocab_enhanced.json` (`2,671`), and all 6 static embedding files; verified with `StaticEmbeddingExtractor(mode='paper'|'enhanced')` (`(128, 300)`).
10. `python -m pytest -v tests/test_dataset_splits.py tests/test_sanitizer.py tests/test_evaluation.py tests/test_guards_and_decision.py` (`2026-12-04`) → **`21 passed` in `10.74 s`** (`0` failures).
11. `colab_extract_transformers.ipynb` AST check (`9` cells) + `3,000`-URL `test.csv` tokenizer parity check against `URLSanitizer` → **`0` diffs** on both `paper` and `enhanced` tracks; [`raw_url_encoder.js`](file:///f:/Projects/url-detection/chrome_extension/raw_url_encoder.js) parity check via `node` vs Python `encode_raw_url_chars` → **identical integer sequence**.

---

## 25. Audit Limitations and Unverified Claims

1. **Phase 2–9 Artifacts Pending:** Contextual embeddings (`trans_*.npy`, `trans_enh_*.npy`, `transformer_pca*.npz`) and retrained Phase 3–5 teacher/student/baseline `.pt` & standalone `.onnx` artifacts await Colab T4 extraction + local CPU training.
2. **Live Neural `/api/v1/scan` & `/api/v1/batch` Blocked Until Phase 3:** Retrained checkpoints (`.pt` + contextual caches) are needed to serve live `/api/v1/scan`.
3. **Live Chrome UI & Extension Popup Rendering Unverified:** Chrome DevTools MCP timed out waiting for host remote-debugging authorization.
4. **Live MongoDB Atlas Persistence Unverified:** No authorized live `MONGODB_URI` was configured in environment variables and sandbox/offline DNS cannot reach Atlas; database CRUD and SHA-256 query redaction were verified live via `in_memory_buffer`.
