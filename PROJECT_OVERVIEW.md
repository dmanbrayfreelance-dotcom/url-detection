# TrackPhish Enhanced: Project Overview & Execution Manual

An end-to-end zero-live-visit phishing URL detection platform based on the IEEE Transactions on Information Forensics and Security (TIFS) 2025 paper:

> **"TrackPhish: A Multi-Embedding Attention-Enhanced 1D CNN Model for Phishing URL Detection"**  
> *Cheemaladinne Kondaiah, Alwyn Roshan Pais, and Routhu Srinivasa Rao (IEEE TIFS 2025, DOI: `10.1109/TIFS.2025.3629558`)*

---

## 1. Project Overview & Architecture

Traditional phishing detectors rely on external WHOIS lookups, DNS queries, or live browser rendering, which introduce latency, trigger server-side cloaking, and risk drive-by payloads. **TrackPhish Enhanced** performs **Zero-Live-Visit URL Inspection**, predicting legitimacy purely from URL syntax, trained multi-embeddings, and deterministic security guards (with optional strict SSRF-safe `HEAD`-only unrolling for known URL shorteners).

### Neural Pipeline & Model Specifications
1. **Sanitization & Delimiter Tokenization (`URLSanitizer`):**
   Decomposes `scheme`, `hostname`, `path`, `query`, `fragment`, and `@` userinfo components; filters stopwords and structural delimiters before feeding model embeddings while preserving full spans for analyst heatmaps.
2. **Multi-Embedding Sequence Representation (`[128, 428]`):**
   - **Static Embeddings (`300d`, trained strictly on `train.csv`):** Word2Vec (`100d`), FastText subword n-grams (`3–6`, `100d`), and GloVe co-occurrence (`100d`).
   - **Contextual Transformer Embeddings (`128d`):** Frozen `distilbert-base-uncased` (`43d`), `distilroberta-base` (`43d`), and `distilgpt2` (`42d`) compressed with training-only covariance PCA (`transformer_pca.npz`), plus optional `xlm-roberta-base` routing gated by `ENABLE_XLMR_FOR_IDN` for non-ASCII/Punycode URLs.
3. **Scaled Dot-Product Fusion Attention + 1D CNN Teacher (`500,619` params):**
   - `FusionAttentionModule` (`4` heads, `128d` hidden dim, padded-token masked) outputs normalized attention weights for explainability.
   - Dual `Conv1D(128, kernel=3, ReLU)` $\to$ `GlobalMaxPooling1D` $\to$ `Dense(256)` $\to$ `Dropout(0.2)` $\to$ `Dense(128)` $\to$ concatenated **6-dim Auxiliary Risk Vector** $\to$ `Linear(1)`.
4. **Knowledge Distillation & INT8 ONNX Compression (`88,583` params):**
   - Distilled Student (`DistilledStudent1DCNN`) trained with $T^2 \cdot \alpha \cdot \mathrm{KL}(\sigma(z_T/T) \parallel \sigma(z_S/T)) + (1-\alpha) \cdot \mathrm{BCE}(y, z_S)$ (`T=3.0`, `alpha=0.6`).
   - Exported to FP32 ONNX (`0.3396 MB`, `2.401 ms` model avg) and `QUInt8` dynamically quantized ONNX (`trackphish_student_int8.onnx`, `0.0902 MB`, `4.005 ms` model avg / `9.454 ms` p95).

---

## 2. Implemented Enhancements Beyond Base Paper

| Enhancement | Problem Addressed | Implementation |
|---|---|---|
| **1. Auxiliary Risk Branch & Rule Guards** | URLs hosted on legitimate platforms (`sites.google.com`, `docs.google.com`, `wixsite.com`), shorteners (`bit.ly`, `tinyurl.com`), raw IP hosts, `@` tricks, and non-Latin IDN/Punycode homoglyphs (`xn--`, Cyrillic/Greek/Arabic/CJK confusables). | `HomoglyphGuard`, `FreeHostAnalyzer`, and `LexicalEntropyAnalyzer` feed both a `6`-dim model auxiliary vector and the unified `make_url_decision()` engine with explicit `verdict_source` (`model` vs. `guard_override`). |
| **2. INT8 ONNX Knowledge Distillation** | Heavy teacher inference overhead and model size on constrained devices. | `88.6k`-param compact student distilled and quantized to `0.0902 MB` ONNX INT8 (`21.3x` smaller than Teacher `.pt`, `2.40 ms` FP32 / `4.01 ms` INT8 model-only latency). |
| **3. Honest Heatmap Separation & Dual Forensics** | Distinguishing learned attention from deterministic rule triggers and helping non-technical users. | Separates trained `attention_weight` from toggleable `🛡️ Guard Overlay` (`rule_flagged` / `RULE` badge) alongside plain-English cards and RFC breakdowns. |
| **4. Production API, Telemetry, Redaction & MV3 Extension** | End-to-end usability, URL privacy in logs, and honest failure reporting. | Startup model warmup (`lifespan`), `<=2048`-char `http`/`https` input validation, SHA-256 query-value redaction in MongoDB (`scan_logs`, `batch_jobs`, `analyst_feedback`), visible in-memory fallback banner, and least-privilege MV3 popup (`Backend unreachable — cannot scan` error handling). |

---

## 3. IEEE Base Paper Reported Context vs. Our Measured Benchmarks

Detailed tables and confusion matrices are maintained in [`RESULTS.md`](RESULTS.md) and [`data/DATASET_CARD.md`](data/DATASET_CARD.md).

### IEEE Base Paper (Reported — Kondaiah et al., TIFS 2025)
- **Reported Dataset:** `121,966` URLs (`84,955` legitimate, `37,011` phishing; `80/20` split of PhishTank, OpenPhish, Alexa, Common Crawl)
- **Reported Accuracy:** **95.41%** (up to **98.55%** on Benchmark D1)
- **Reported Recall (TPR):** **94.88%**
- **Reported F1-Score:** **93.10%**
- **Reported False Positive Rate (FPR):** **1.44%**
- **Reported Server Latency:** `550 ms` on 16-core Intel Xeon / 64 GB RAM

### TrackPhish Enhanced (Measured — `data/processed/test.csv`, `n = 3,000` from 30k UCI PhiUSIIL)
- **TF-IDF Char N-grams (3–5) + LR Baseline:** `99.77%` Acc, `100.00%` Prec, `99.23%` Recall, `99.61%` F1, `0.00%` FPR (`0.9988` AUC). *(Operates on full raw URLs including `https://`, `www.`, and TLDs without stopword stripping.)*
- **Paper Teacher (`aux_dim=0`, model-only):** `89.63%` Acc, `89.37%` Prec, `74.75%` Recall, `81.41%` F1, `3.88%` FPR (`0.9192` AUC).
- **Enhanced Teacher (`aux_dim=6`, model-only):** `89.97%` Acc, `90.45%` Prec, `74.86%` Recall, `81.92%` F1, `3.45%` FPR (`0.9253` AUC), `14.587 ms` model avg (`1.9173 MB`).
- **Enhanced + Rule Guards (`make_url_decision`, offline):** `89.97%` Acc, `90.24%` Prec, `75.08%` Recall, `81.97%` F1, `3.54%` FPR (`0.9252` AUC).
- **Distilled Student (ONNX FP32, model-only):** `90.53%` Acc, `91.52%` Prec, `75.85%` Recall, `82.95%` F1, `3.06%` FPR (`0.9264` AUC), `2.401 ms` model avg (`0.3396 MB`).
- **Distilled Student (ONNX INT8, model-only):** `90.43%` Acc, `91.94%` Prec, `75.08%` Recall, `82.66%` F1, `2.87%` FPR (`0.9209` AUC), `4.005 ms` model avg (`0.0902 MB`).
- **End-to-End Bottleneck Note:** Uncached single-URL CPU execution averages `~3.6 s` because frozen transformer extraction accounts for `>99%` of wall-clock latency (`3,577.4 ms`), while model-only ONNX execution takes `2.4–4.0 ms`.

---

## 4. Setup, ML Pipeline & Runtime Commands

### Setup (Python `>=3.10`, Node.js `>=18`)
```powershell
python -m venv venv
.\venv\Scripts\activate               # Linux/macOS: source venv/bin/activate
pip install -r requirements.txt
pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements-train.txt   # Dataset prep, training, eval & distillation
npm --prefix frontend install
npm --prefix frontend run build
```
*(Note: [`requirements.txt`](requirements.txt) pins `scipy>=1.11.0,<1.18.0` and [`requirements-train.txt`](requirements-train.txt) pins `torch>=2.1.0,<2.11.0` for Windows Smart App Control compatibility with compiled `.pyd`/`.dll` binaries.)*

### Full ML Pipeline Regeneration
```bash
python -m ml_pipeline.data.prepare_dataset --target-total 30000 --seed 42
python -m ml_pipeline.preprocessing.build_vocab
python -m ml_pipeline.embeddings.train_static
# Contextual embeddings: run colab_extract_transformers.ipynb (T4 GPU) or CPU benchmark:
python -m ml_pipeline.embeddings.extract_transformers --benchmark 200
python -m ml_pipeline.training.train --epochs 10 --batch-size 64 --patience 3
python -m ml_pipeline.training.evaluate --batch-size 64
python -m ml_pipeline.training.distill --epochs 12 --batch-size 64
```
For detailed artifact outputs and dependencies, see [`ml_pipeline/artifacts/README.md`](ml_pipeline/artifacts/README.md).

### Application & Tests
```bash
# Start FastAPI backend
uvicorn backend.main:app --host 127.0.0.1 --port 8000

# Start Vite dev frontend (second terminal)
cd frontend && npm run dev

# Run full pytest suite (39 tests across 9 suites)
pytest -v
```

### Chrome Extension (Manifest V3)
1. Open `chrome://extensions/` and toggle **Developer mode**.
2. Click **Load unpacked** and select `chrome_extension`.
3. Permissions are scoped strictly to `activeTab`, `storage`, and explicit localhost/Render hosts (no `<all_urls>` or `content_scripts`). When the API is offline, the popup clearly displays `"Backend unreachable — cannot scan"`.

---

## 5. Deployment Targets & API Usage

- **Frontend Configuration (`vercel.json`):** Vite build outputting `frontend/dist` (`VITE_API_BASE_URL` sets production API origin; local sessions on `localhost`/`127.0.0.1` automatically target `127.0.0.1:8000`).
- **Backend Configuration (`backend/Dockerfile`, `render.yaml`):** FastAPI served via `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`.
- **Docker Compose (`docker-compose.yml`):** Starts backend (`8000`) and frontend (`5173`) with local artifact mount.

### Example Requests (Local Backend)
```bash
# Health + startup warmup + fallback visibility
curl http://127.0.0.1:8000/health

# Scan single URL with INT8 ONNX Student
curl -X POST http://127.0.0.1:8000/api/v1/scan \
  -H "Content-Type: application/json" \
  -d '{"url": "https://sites.google.com/view/paypal-verify", "inference_mode": "onnx_student"}'

# Batch scan
curl -X POST http://127.0.0.1:8000/api/v1/batch \
  -H "Content-Type: application/json" \
  -d '{"urls": ["https://www.google.com", "https://sites.google.com/view/paypal-verify"], "inference_mode": "onnx_student"}'

# Fetch held-out measured benchmarks vs IEEE paper card
curl http://127.0.0.1:8000/api/v1/analytics/benchmarks
```

---

## 6. MongoDB Atlas Collections & Privacy

Collections created under `MONGODB_DB_NAME` (`trackphish_enhanced`), with automatic `in_memory_buffer` fallback visible via `/health` (`using_in_memory_fallback: true`) and the Dashboard banner when Atlas TLS/network access is unavailable:
1. **`scan_logs`**: Redacted `url` (`query_redacted`), `normalized_url`, `verdict`, `verdict_source`, `model_version`, `confidence`, `risk_score`, `model_mode`, `model_latency_ms`, `latency_ms`, `tokens` (raw attention weights + separate rule flags), `guards`, `created_at`.
2. **`batch_jobs`**: `job_id`, `total_urls`, `phishing_count`, `legitimate_count`, `avg_latency_ms`, `status`, privacy-redacted `results`, `created_at`.
3. **`analyst_feedback`**: `scan_id`, privacy-redacted `url`, `predicted_verdict`, `corrected_verdict`, `notes`, `created_at`.
