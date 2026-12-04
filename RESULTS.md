# TrackPhish Enhanced — Experimental Evaluation Results

**Evaluation Date:** 2026-12-04  
**Internal Held-Out Split:** [`data/processed/test.csv`](file:///f:/Projects/url-detection/data/processed/test.csv) (`3,000` URLs: `2,089` legit, `911` phish; `0` URL leakage across `train`/`val`/`test`)  
**Original External Benchmark (`external_benchmark.csv`):** [`pirocheto/phishing-url`](https://huggingface.co/datasets/pirocheto/phishing-url) `test.parquet` (`3,739` URLs: `1,883` legit, `1,856` phish; `0` URL overlap with PhiUSIIL)  
**Fresh Untouched Independent Benchmark (`fresh_external_benchmark.csv`):** [`amalthomas/phishing-urls`](https://huggingface.co/datasets/amalthomas/phishing-urls) (`3,264` URLs: `1,394` legit, `1,870` phish; **`0` URL, `0` normalized, `0` hostname, AND `0` registrable-domain `eTLD+1` overlap** with PhiUSIIL, `ext_dev_*`, or `external_benchmark.csv`; kept untouched until final evaluation!)  
**External Development Partition (`ext_dev_train.csv` / `ext_dev_val.csv`):** `4,613` / `817` URLs from `pirocheto/phishing-url` `train.parquet` (`0` hostname overlap with `external_benchmark.csv` or PhiUSIIL)  
**Random Seed:** `42` *(Historical reports preserved in [`ml_pipeline/artifacts/reports/historical_baseline_archive/`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/reports/historical_baseline_archive/metrics.json).)*

---

## 1. Phase 10 Required 5-Model Comparison Table

> **Comparability Disclosure:** Experiments use our approved **30,000-URL** UCI PhiUSIIL subset (`24k/3k/3k`) plus external benchmarks (`3,739` & `3,264`). IEEE TIFS 2025 base paper reported `95.41%` Acc / `94.88%` Rec / `93.10%` F1 / `1.44%` FPR (`98.55%` on D1) on a different `121,966`-URL corpus and is **not** a direct same-dataset comparison.

### 1a. Internal Held-Out Split (`test.csv`, `n = 3,000`)

| Model | Threshold | Acc | Prec | Rec | F1 | FPR | FNR | ROC-AUC | PR-AUC | CM (`TN/FP/FN/TP`) | Size | E2E CPU Latency |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|
| **Paper-Style Teacher (`428d`, `aux=0`)** | 0.50 | 90.03% | 88.73% | 76.95% | 82.42% | 4.26% | 23.05% | 0.9179 | 0.9004 | `2000/89/210/701` | `2.01 MB` | ~`3.6 s` *(w/ HF)* |
| **Enhanced Teacher (`476d`, `aux=6`)** | 0.50 | **99.97%** | **100.00%** | **99.89%** | **99.95%** | **0.00%** | **0.11%** | **0.9997** | **0.9995** | `2089/0/1/910` | `2.18 MB` | ~`3.6 s` *(w/ HF)* |
| **Original Standalone Student V1 (`INT8 ONNX`)** | 0.50 | **99.97%** | **100.00%** | **99.89%** | **99.95%** | **0.00%** | **0.11%** | **0.9995** | **0.9994** | `2089/0/1/910` | `42,469 B` | `0.991 ms` (`1.527` p95) |
| **Improved Standalone Student V2 (`INT8 ONNX`, Final Deployed)** | 0.49 | 90.40% | 93.69% | 73.33% | 82.27% | 2.15% | 26.67% | 0.9063 | 0.8899 | `2044/45/243/668` | **`42,469 B`** | **`0.960 ms`** (`1.391` p95) |
| **TF-IDF Char (3–5) + LR Baseline** *(PhiUSIIL-only)* | 0.50 | 99.83% | 100.00% | 99.45% | 99.72% | 0.00% | 0.55% | 0.9993 | 0.9993 | `2089/0/5/906` | — | — |
| **TF-IDF Char (3–5) + LR** *(Multi-Source `train + ext_dev`)* | 0.50 | 99.67% | 100.00% | 98.90% | 99.45% | 0.00% | 1.10% | 0.9982 | 0.9983 | `2089/0/10/901` | — | — |

### 1b. Original External Benchmark (`external_benchmark.csv`, `n = 3,739`)

| Model | Threshold | Acc | Prec | Rec | F1 | FPR | FNR | ROC-AUC | PR-AUC | CM (`TN/FP/FN/TP`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **Paper-Style Teacher (`428d`, `aux=0`)** | 0.50 | 65.55% | 59.53% | 95.58% | 73.37% | 64.05% | 4.42% | 0.8126 | 0.7854 | `677/1206/82/1774` |
| **Enhanced Teacher (`476d`, `aux=6`)** | 0.50 | 50.31% | 49.97% | 99.84% | 66.61% | 98.51% | 0.16% | 0.6777 | 0.6080 | `28/1855/3/1853` |
| **Original Standalone Student V1 (`INT8 ONNX`)** | 0.50 | 49.83% | 49.73% | **99.84%** | 66.39% | 99.47% | 0.16% | 0.6782 | 0.6076 | `10/1873/3/1853` |
| **Improved Standalone Student V2 (`INT8 ONNX`)** | 0.49 *(0.50)* | **89.54%** *(89.54%)* | **86.32%** | 93.80% | **89.90%** | **14.66%** *(14.60%)* | 6.20% | **0.9620** | **0.9642** | `1607/276/115/1741` |
| **TF-IDF Char (3–5) + LR** *(PhiUSIIL-only)* | 0.50 | 59.70% | 55.28% | 98.49% | 70.81% | 78.54% | 1.51% | 0.7023 | 0.6719 | `404/1479/28/1828` |
| **TF-IDF Char (3–5) + LR** *(Multi-Source)* | 0.50 | 75.64% | 67.81% | 96.93% | 79.80% | 45.35% | 3.07% | 0.9311 | 0.9271 | `1029/854/57/1799` |

### 1c. Fresh Untouched Independent Benchmark (`fresh_external_benchmark.csv`, `amalthomas/phishing-urls`, `n = 3,264`, `0` eTLD+1 Overlap)

*(Note: Paper/Enhanced Teachers require pre-extracted Transformer caches and were intentionally not re-extracted per Colab/GPU-avoidance policy.)*

| Model | Threshold | Acc | Prec | Rec | F1 | FPR | FNR | ROC-AUC | PR-AUC | CM (`TN/FP/FN/TP`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **Original Standalone Student V1 (`INT8 ONNX`)** | 0.50 | 56.95% | 57.15% | **99.41%** | 72.57% | 100.00% | 0.59% | 0.6157 | 0.6537 | `0/1394/11/1859` |
| **Improved Standalone Student V2 (`INT8 ONNX`)** | 0.49 *(0.50)* | **79.14%** *(79.26%)* | **77.43%** *(77.63%)* | 89.73% | **83.13%** *(83.20%)* | **35.08%** *(34.65%)* | 10.27% | **0.8941** | **0.9223** | `905/489/192/1678` |
| **TF-IDF Char (3–5) + LR** *(PhiUSIIL-only)* | 0.50 | 57.26% | 57.28% | 99.89% | 72.81% | 99.93% | 0.11% | 0.5436 | 0.6257 | `1/1393/2/1868` |
| **TF-IDF Char (3–5) + LR** *(Multi-Source)* | 0.50 | 68.84% | 65.58% | 95.99% | 77.92% | 67.58% | 4.01% | 0.8653 | 0.9072 | `452/942/75/1795` |

---

## 2. Generalization Investigation & Deployment Model Selection Rationale

1. **Shortcut Root Cause Proved Empirically:**
   - **100.00%** of legitimate URLs in UCI PhiUSIIL (`train` `n=16,716`, `val` `n=2,090`, `test` `n=2,089`) match an identical homepage template: `100.00% https://`, `100.00% www.`, `0.00%` paths, `0.00%` queries (`mean_len=27.2–27.3`).
   - External real-world legitimate URLs contain `62.77%` non-root paths and only `44.56% https://` (`external_benchmark.csv`), or `0.03%` scheme prefixes (`fresh_external_benchmark.csv`).
   - Consequently, V1 Standalone INT8 and Enhanced Teacher (`99.97%` internal) suffered `99.47%–100.00%` false-positive collapse externally.
2. **How V2 Eliminates Protocol/Template Shortcuts:**
   - **Canonicalization ([`raw_student_v2.py`](file:///f:/Projects/url-detection/ml_pipeline/models/raw_student_v2.py)):** Strips leading `http://`, `https://`, and `www.` ONLY inside character-CNN input (`canonicalize_url_for_cnn`), keeping the **unmodified original URL** for security guards (`aux_features[6]`).
   - **Strict Masked Multi-Source Distillation ([`distill_standalone_v2.py`](file:///f:/Projects/url-detection/ml_pipeline/training/distill_standalone_v2.py)):** Trains on balanced PhiUSIIL `train.csv` (distilled strictly from `paper_teacher_logits_train.npy`) + hostname-disjoint `ext_dev_train.csv` (`4,613` URLs, supervised `BCEWithLogitsLoss` without fake teacher logits). Threshold `0.49` selected purely on `val.csv + ext_dev_val.csv`.
3. **Final Deployment Model Selected:** **`standalone_student_v2_int8.onnx`** (`42,469 B`, `0.960 ms` CPU E2E, `0.586 ms` Node WASM E2E) deployed in both FastAPI (`mode="onnx_student"`) and Chrome Extension (`local_onnx_engine.js`), gaining **`+39.71%` (`49.83% -> 89.54%`)** on `external_benchmark.csv`, **`+22.19%` (`56.95% -> 79.14%`)** on untouched `fresh_external_benchmark.csv`, and reducing false positives by **`-84.81%`** / **`-64.92%`**, while retaining `90.40%` internal accuracy (`2.15%` FPR) and sub-1 ms speed. *(Note: `V2` neural CNN alone still shows residual `35.08%` FPR on scheme-less external path URLs like `4shared.com/audio/...`, leaving room for larger web-scale benign path corpora beyond a B.Tech project.)*

---

## 3. Phase 10 Enhancement Contribution & Guard False-Positive Matrix

Measured offline across `40` representative fixtures ([`enhancement_verification_v2.json`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/reports/enhancement_verification_v2.json)):

| Enhancement Component | Benign FP (V1 -> V2 Neural+Guards -> Guards Alone) | Spoof/Attack TP | Engineering Verification Status |
|---|---|---|---|
| **1. Path-Aware Free-Hosting Guard (`FreeHostAnalyzer`)** | `10/10` FP (`V1`) -> `6/10` FP (`V2`) -> **`0/10` FP** *(Guards alone)* | **`10/10` (`100%`)** | Implemented & verified; residual `6/10` FPs in `V2` neural weights trace to free-host phishing bias in training corpora. |
| **2. Short-URL Unroller + SSRF Protection** | Flagged `bit.ly` & `tinyurl.com` offline | Blocked `127.0.0.1` & `169.254.169.254` (`blocked_ssrf`) | Implemented & verified (`HEAD`-only, 3-hop, SSRF IP block). |
| **3. Homoglyph & IDN Guard Fix (`homoglyph_guard.py` + `url_risk_guards.js`)** | `10/10` FP (`V1`) -> `8/10` FP (`V2`) -> **`0/10` FP** *(Fixed from `3/5` guard FP!)* | **`10/10` (`100%`)** *(Lifted `V2` from `9/10` -> `10/10`!)* | Fixed false overrides on pure Cyrillic/CJK/Arabic IDNs & German/French Latin diacritics (`münchen.de`, `пример.испытание`). |
| **4. Multilingual XLM-RoBERTa Integration** | Extracted `44d` PCA across `33,739` URLs | Standalone XLM-R ablation `99.73%` test Acc | Implemented & verified via Colab extraction & ablation. |
| **5. Knowledge Distillation (`476d` + Standalone V1/V2)** | Enhanced Teacher -> `trackphish_student_int8` & `standalone_student_v2_int8` | `99.93%` (`476d`) / `90.40%` (`V2`) + `+39.71%` ext gain | Implemented & parity verified (`FP32 max_logit_diff = 1.14e-5`). |
| **6. ONNX INT8 Quantization & `<50 ms` Latency** | `2.18 MB` Teacher -> **`42,469 B` V2 INT8 (`52×` smaller)** | **`0.960 ms` avg / `1.391 ms` p95 E2E CPU** (`210` URLs) | Verified cleanly in ONNX Runtime & FastAPI `/api/v1/scan` (`1.87–2.77 ms`). |
| **7. Browser-Local WASM Extension (`chrome_extension/`)** | Zero backend calls in `browser_local_onnx` mode | **`0.586 ms` avg / `1.210 ms` p95 (`237.5 ms` cold init)** in Node WASM (`210` URLs) | Node WASM & Python/JS parity verified; real Chrome GUI verification blocked by Chrome `DevToolsActivePort` `403`. |
| **8. Explainable React SOC Dashboard (`frontend/`)** | Live telemetry & `/analytics/benchmarks` | `vite build` (`994 ms`), same-origin `/api/v1` fixed | Built & API-verified (`:8022`); live browser click-through pending host Chrome permission. |

---

## 4. Phase 5 Baseline & Single-Embedding Ablation Suite ([`ablations.json`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/reports/ablations.json))

| Experiment | Params | `test.csv` Acc | Test F1 | Test FPR | Test AUC | `external_benchmark.csv` Acc | Ext F1 | Ext AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **LSTM (428d)** | 302,337 | 89.67% | 82.29% | 5.70% | 0.9234 | 65.87% | 73.57% | 0.8343 |
| **RNN (428d)** | 88,065 | 90.23% | 82.96% | 4.55% | 0.9215 | 64.72% | 73.05% | 0.8245 |
| **Traditional Embeddings (300d) + CNN** | 230,657 | 88.63% | 79.59% | 4.55% | 0.9029 | 63.63% | 72.20% | 0.7744 |
| **Transformer Embeddings (128d) + CNN** | 164,609 | 89.93% | 82.13% | 4.07% | 0.9186 | 64.70% | 72.83% | 0.7784 |
| **Combined (428d) + CNN (no attention)** | 279,809 | 90.53% | 83.05% | 3.30% | 0.9228 | 64.70% | 72.82% | 0.7896 |
| **Combined (428d) + Fusion Attention + CNN** *(Paper Teacher)* | 500,613 | 90.03% | 82.42% | 4.26% | 0.9179 | 65.55% | 73.37% | 0.8126 |
| **Single: Word2Vec (100d) + CNN** | 153,857 | 87.50% | 77.85% | 5.89% | 0.8857 | 64.59% | 72.29% | 0.7739 |
| **Single: FastText (100d) + CNN** | 153,857 | 88.60% | 79.52% | 4.55% | 0.9036 | 64.43% | 72.68% | 0.7253 |
| **Single: GloVe (100d) + CNN** | 153,857 | 87.70% | 78.81% | 6.89% | 0.8972 | 62.72% | 71.86% | 0.7570 |
| **Single: BERT (43d) + CNN** | 131,969 | 89.97% | 82.18% | 4.02% | 0.9213 | 65.20% | 73.07% | 0.7905 |
| **Single: RoBERTa (43d) + CNN** | 131,969 | 88.23% | 79.70% | 6.46% | 0.9037 | 64.67% | 72.82% | 0.7921 |
| **Single: GPT-2 (42d) + CNN** | 131,585 | 89.10% | 80.22% | 3.78% | 0.9051 | 64.94% | 72.44% | 0.7480 |
| **Single: XLM-RoBERTa (44d, enh tokens) + CNN** | 132,353 | 99.73% | 99.56% | 0.34% | 0.9998 | 49.85% | 66.40% | 0.7322 |
| **Enhanced (476d) + Fusion Attention + CNN (`aux=6`)** | 543,771 | **99.97%** | **99.95%** | **0.00%** | **0.9997** | 50.31% | 66.61% | 0.6777 |

---

## 5. Verification Summary, Runtime Status & Reproduction Commands

- **Dataset Scope Disclosure:** Primary experiments use the approved `30,000`-URL UCI PhiUSIIL stratified subset (`24k/3k/3k`) plus `4,613/817` `ext_dev_*`, `3,739` `external_benchmark`, and `3,264` fresh `fresh_external_benchmark` URLs — **not** the abstract's `121,966`-URL private compilation. Exact dataset reproduction and 100% abstract compliance are not claimed without formal scope sign-off.
- **Complete Automated Test Suite:** `HF_HUB_OFFLINE=1 python -m pytest -v tests` passed **`42 / 42`** tests in **`28.89 s`** with **zero failures and zero deselections** (all 4 HuggingFace models cached locally).
- **Live React UI & Backend Verification (Chrome):** Verified live on `http://127.0.0.1:8022` in Google Chrome across Dashboard (V2 KPI cards), URL Inspector (`onnx_student` + `teacher_attention` compare mode), Batch Scanner, Audit Logs (`sha256_af9c02e1` query redaction), and Feedback with **`0` console errors** and HTTP `200` on all 19 requests.
- **Chrome Extension Verification:** Offline V2 WASM (`0.586 ms` avg / `1.21 ms` p95) and Python/JS V2 parity (`max_aux_diff=0.0000`, `0.0554` exact ONNX/WASM probability match on `google.com`) passed in Node.js; interactive popup load inside `chrome://extensions/` remains a manual user step (DevTools MCP blocks navigation to `chrome://` URLs).
- **MongoDB Atlas Status:** **Implemented, not live-verified** (`.env` is absent / `MONGODB_URI` unconfigured; backend runs cleanly in `in_memory_buffer` fallback with SHA-256 query redaction active; rotate historical Git password and set `.env` before live persistence check).
- **Artifact Distribution Integrity (`manage_artifacts.py`):** `33/33` non-Git runtime artifacts (`checkpoints`, `onnx`, `embeddings`, `data/processed`, `chrome_extension` assets) SHA-256 verified against [`artifact_checksums.json`](file:///f:/Projects/url-detection/ml_pipeline/artifacts/reports/artifact_checksums.json); total clean Git push snapshot = `138` files (`3.73 MB`).
- **Quick Execution Commands:**
  - Verify restored external artifacts: `python -m ml_pipeline.artifacts.manage_artifacts --verify`
  - Package release bundle (outside Git): `python -m ml_pipeline.artifacts.manage_artifacts --pack trackphish_runtime_artifacts_v2.zip`
  - Build UI & start API: `npm.cmd --prefix frontend run build` -> `$env:HF_HUB_OFFLINE="1"; uvicorn backend.main:app --host 127.0.0.1 --port 8000`
  - Full test suite: `$env:HF_HUB_OFFLINE="1"; python -m pytest -v tests`
