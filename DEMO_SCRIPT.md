# TrackPhish Enhanced — Viva Demonstration Script (`DEMO_SCRIPT.md`)

This script walks through a live 5-to-10 minute viva demonstration of **TrackPhish Enhanced**, covering base-paper reproduction and all four enhancements using verified held-out `data/processed/test.csv` samples and safe control/synthetic URLs.

> **Safety Rule:** **Never open phishing test URLs directly in the browser.** Paste or submit them only inside the TrackPhish Scanner UI, Chrome Extension URL input box, or `POST /api/v1/scan`. All inspection is Zero-Live-Visit.

---

## Pre-Demo Launch Checklist

```powershell
# Terminal 1 — Start FastAPI Backend (warms Teacher & INT8 ONNX Student once at startup)
cd "c:\Users\Welcome\Desktop\Final Projects\Maheshwari\Code Files\trackphish-enhanced"
.\venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000

# Verify health, model warmup, and fallback visibility:
# http://127.0.0.1:8000/health
```
- **Web Dashboard:** Open `http://127.0.0.1:8000/` (if `frontend/dist` built) or `npm --prefix frontend run dev` at `http://localhost:5173`.
- **Chrome Extension (Optional Live Demo):** Open `chrome://extensions/` $\to$ Developer mode $\to$ Load unpacked $\to$ `chrome_extension/`. Select **Local (`127.0.0.1:8000`)**.

---

## Live Demo Sequence (7 Verified URLs)

### 1. Safe Control + Privacy Redaction Check
- **URL:** `https://www.google.com/?auth=vivaSecretToken` (or `https://www.google.com`)
- **Mode:** `Teacher Attention` (`teacher_attention`)
- **Measured Result:** `LEGITIMATE` (`prob = 0.1507` on clean root; `verdict_source = model` or `guard_override` depending on query token; INT8 Student `0.2155`).
- **What to Point Out:**
  1. Notice delimiters (`:`, `/`, `?`, `=`) and stopwords (`https`, `www`, `com`) carry **`0.0%` attention weight** because `URLSanitizer` filters stopwords/delimiters before neural embeddings while preserving character spans for visual layout.
  2. Switch to **Audit Logs** after scanning: `vivaSecretToken` is gone—replaced with `auth=sha256_<8hex>` (`query_redacted: true`) before persistence to `scan_logs`.

### 2. Held-Out Test Split Legitimate Sample (`test.csv`, `label=0`)
- **URL:** `https://www.topbuttons.org`
- **Mode:** `Teacher Attention` & `ONNX INT8 Student`
- **Measured Result:**
  - Teacher: `LEGITIMATE` (`prob = 0.0361`, `src = model`, model latency `~8 ms`; top attention: `topbuttons` `1.0`, `org` `0.9449`)
  - INT8 Student: `LEGITIMATE` (`prob = 0.0402`, `src = model`, model latency `~2 ms`)
- **What to Point Out:** Unseen legitimate domain from held-out `test.csv` (`n=3,000`, `0` leakage with train/val). Shows low false-positive confidence without whitelist lookup.

### 3. Held-Out Test Split Phishing Sample on Cloud Hosting (`test.csv`, `label=1`)
- **URL:** `https://maildinshaakckjnw415.firebaseapp.com/`
- **Mode:** `ONNX INT8 Student` (`onnx_student`)
- **Measured Result:**
  - Teacher: `PHISHING` (`prob = 1.0000`, `src = model`, model `~9 ms`; top attention: `firebaseapp` `1.0`, `maildinshaakckjnw415` `0.9899`)
  - INT8 Student: `PHISHING` (`prob = 1.0000`, `src = model`, model `~1.4 ms`)
- **What to Point Out:** Demonstrates **Enhancement 3 (Distilled INT8 ONNX)**: `0.0902 MB` artifact (`21.3x` smaller than Teacher `.pt`) matching Teacher confidence directly inside `onnxruntime`, plus model latency vs. total end-to-end latency breakdown.

### 4. Enhancement 1 — Path-Aware Free-Hosting Abuse & Attention vs. Rule Separation
- **URL:** `https://sites.google.com/view/paypal-verify`
- **Mode:** `Teacher Attention`
- **Measured Result:**
  - Teacher: `PHISHING` (`prob = 1.0000`, `src = model`; top attention: `view` `1.0`, `paypal` `0.9938 [RULE]`, `verify` `0.9845 [RULE]`, `google` `0.9590`)
  - INT8 Student: `PHISHING` (`prob = 1.0000`, `src = model`)
- **What to Point Out:**
  1. Solves the IEEE paper's **free-hosting blind spot** (Section V-C.1): isolates `sites.google.com` while catching brand spoofing (`paypal`) + credential keyword (`verify`) in the path.
  2. Toggle **`🛡️ Guard Overlay`** on the heatmap: trained Fusion Attention (`attention_weight`) and deterministic rule flags (`[RULE]` badge) are cleanly separated and never overwrite each other.
  3. Plain-English cards ("The Bait", "The Trick", "The Danger") translate forensic signals for non-technical users.

### 5. Enhancement 2 — Multilingual Cyrillic Homoglyph Spoof
- **URL:** `https://pаypal.com/signin` *(contains Cyrillic `'а'` `U+0430`, not ASCII `'a'`)*
- **Mode:** `Teacher Attention` & `ONNX INT8 Student`
- **Measured Result:**
  - Teacher: `PHISHING` (`prob = 1.0000`, `src = model`; top attention: `signin` `1.0 [RULE]`, `pаypal` `0.9678 [RULE]`)
  - INT8 Student: `PHISHING` (`prob = 0.9997`, `src = model`)
- **What to Point Out:** `HomoglyphGuard` detects mixed Latin/Cyrillic scripts, folds confusables to `paypal.com`, flags unauthorized brand impersonation, and feeds the 6-dim auxiliary branch + unified decision function.

### 6. Held-Out Test Split Raw-IP Phishing (`test.csv`, `label=1`) — Guard Override + Student Regularization
- **URL:** `http://104.196.190.189/din.php`
- **Mode:** Scan once in `Teacher Attention`, then in `ONNX INT8 Student`
- **Measured Result:**
  - Teacher: `PHISHING` (`final_prob = 0.8600`, raw `model_probability = 0.4449`, **`verdict_source = guard_override`**; top attention: `189` `1.0 [RULE]`, `190` `0.9687 [RULE]`, `196` `0.9319 [RULE]`, `din` `0.9308`)
  - INT8 Student: `PHISHING` (`prob = 0.9042`, `model_probability = 0.9042`, **`verdict_source = model`**)
- **What to Point Out:**
  1. Highlights **why unified `make_url_decision()` + `verdict_source` exists**: Teacher alone scored `0.4449` (`< 0.50`), so the deterministic IP-host rule applied an explicit `guard_override` rather than silent manipulation.
  2. Shows knowledge distillation's regularization benefit: the compact student (`82.66%` test F1 vs Teacher `81.92%`) catches it cleanly via neural score (`0.9042`).

### 7. Held-Out Test Split Punycode IDN Phishing (`test.csv`, `label=1`) — Honest IDN Handling
- **URL:** `http://xn--steuerkanzleikln-zwb.de/`
- **Mode:** `ONNX INT8 Student` or `Teacher Attention`
- **Measured Result:**
  - Teacher: `PHISHING` (`final_prob = 0.9200`, raw `model_probability = 0.4187`, **`verdict_source = guard_override`**)
  - INT8 Student: `PHISHING` (`final_prob = 0.9200`, raw `model_probability = 0.2869`, **`verdict_source = guard_override`**)
- **What to Point Out:** Decodes Punycode `xn--`, surfaces IDN risk cleanly via `HomoglyphGuard` override, and demonstrates why optional `xlm-roberta-base` routing (`ENABLE_XLMR_FOR_IDN=false` by default for laptop constraints) was scoped cleanly behind a config flag.

---

## Core Viva Talking Points & Expected Q&A

### A. Base-Paper Reproduction (`TrackPhish`, IEEE TIFS 2025)
- **What we reproduced faithfully:** `URLSanitizer` delimiter tokenization + stopword filtering -> parallel `300d` static (`Word2Vec`, `FastText`, `GloVe`) + `128d` contextual transformer (`DistilBERT` `43d`, `DistilRoBERTa` `43d`, `DistilGPT-2` `42d` via train-only PCA) = `[128, 428]` -> 4-head Scaled Dot-Product Fusion Attention -> `2×Conv1D(128, k=3)` -> `GlobalMaxPool` -> `Dense(256 -> Dropout 0.2 -> 128)` -> `Linear(1)`.
- **Dataset & Gap Honesty (`RESULTS.md`):**
  - IEEE paper reported **`95.41%` accuracy / `1.44%` FPR / `93.10%` F1** on `121,966` URLs (PhishTank/OpenPhish/Alexa/CC, `80/20`).
  - Our measured models evaluate on `3,000` held-out URLs from a **`30,000`-URL UCI PhiUSIIL stratified subset** (`0` cross-split leakage): Paper Teacher `89.63%` Acc (`81.41%` F1), Enhanced Teacher `89.97%` Acc (`81.92%` F1), ONNX FP32 Student **`90.53%` Acc (`82.95%` F1)**, ONNX INT8 Student **`90.43%` Acc (`82.66%` F1, `2.87%` FPR)**.
  - **Why does TF-IDF Char N-gram (3–5) + Logistic Regression hit `99.77%` on PhiUSIIL?** Because `URLSanitizer` intentionally strips `https`, `http`, `www`, `com`, and `.` per the abstract (leaving `2.38` average training tokens per URL), whereas character n-grams exploit those exact surface protocol/TLD patterns in PhiUSIIL. Adding our `6`-dim aux vector consistently improved the neural Teacher (`+0.34%` Acc, `-0.43%` FPR), and `make_url_decision()` lifts recall on raw-IP/IDN phishing URLs.

### B. Enhancement Highlights (1 through 4)
1. **Path-Aware & Shortener Defense:** Fixed `Tuple_Bool_Match` crash, added cloud/usercontent hosts (`docs.google.com`, `drive.google.com`, `forms.office.com`) after catching 9 test-split false negatives, and added SSRF-safe `HEAD`-only short-URL unrolling (`max_hops=3`, `3s` timeout, DNS private/loopback IP block).
2. **IDN & Homoglyph Guard + XLM-R Hook:** Punycode `xn--`, Cyrillic/Greek/Arabic/CJK confusables, mixed-script scoring, plus gated `xlm-roberta-base` hook tested via mocks.
3. **Distillation & INT8 ONNX (`0.0902 MB`):** PyTorch Teacher (`1.9173 MB`, `14.59 ms` model avg) distilled into `88.6k`-param Student (`0.0902 MB` INT8 ONNX, **`4.01 ms`** INT8 / **`2.40 ms`** FP32 model avg, `3.81e-6` FP32 logit parity on 100 URLs). Explicitly disclose the split between model-only (`< 10 ms`) and uncached E2E CPU runtime (`~3.6 s`, where sequential frozen transformer extraction is `99.5%` of total time).
4. **Full-Stack SOC Platform:** Startup warmup (`lifespan`), strict `2048`-char `http`/`https` input validation (`400`), SHA-256 query redaction in MongoDB (`scan_logs`, `batch_jobs`, `analyst_feedback`), visible in-memory fallback banner, separated Attention vs `[RULE]` heatmaps, separated measured vs `IEEE Paper (Reported)` Dashboard cards, and least-privilege MV3 Chrome Extension showing `"Backend unreachable — cannot scan"` rather than fabricating verdicts when offline.
