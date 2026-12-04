# TrackPhish Enhanced — Experimental Evaluation Results

**Evaluation Date:** 2026-12-01  
**Held-Out Evaluation Split:** `data/processed/test.csv` (`3,000` URLs: `2,089` legitimate, `911` phishing; `0` overlap with `train.csv` or `val.csv`)  
**Decision Threshold:** `0.50` (raw model rows have **`rule_override_applied: false`**; Phase 6 row reports **`make_url_decision`** offline guard comparison)  
**Random Seed:** `42`  

---

## 1. Test-Split Model Comparison vs. IEEE Base Paper

> **Comparability Disclosure:** Every row under **"Ours (Measured)"** was evaluated strictly on the 3,000-URL held-out test split of our 30,000-URL UCI PhiUSIIL subset. The **"IEEE Paper (Reported)"** row quotes Kondaiah et al. (IEEE TIFS 2025) on their 121,966-URL dataset (80/20 split) for reference only and is **not** a direct apples-to-apples comparison on identical data.

| Model / Source | Dataset & Split | Accuracy | Precision | Recall (TPR) | F1-Score | FPR | ROC-AUC |
|---|---|---:|---:|---:|---:|---:|---:|
| **IEEE Paper (Reported)** — TrackPhish | 121,966 URLs (PhishTank/OpenPhish/Alexa/CC, 80/20) | 95.41% *(98.55% on D1)* | — | 94.88% | 93.10% | 1.44% | — |
| **Ours (Measured)** — Baseline: TF-IDF Char N-grams (3–5) + Logistic Regression | 30k PhiUSIIL subset (`test.csv`, `n=3,000`) | **99.77%** | **100.00%** | **99.23%** | **99.61%** | **0.00%** | **0.9988** |
| **Ours (Measured)** — TrackPhish Paper Teacher (`aux_dim=0`, model-only) | 30k PhiUSIIL subset (`test.csv`, `n=3,000`) | 89.63% | 89.37% | 74.75% | 81.41% | 3.88% | 0.9192 |
| **Ours (Measured)** — TrackPhish Enhanced Teacher (`aux_dim=6`, model-only) | 30k PhiUSIIL subset (`test.csv`, `n=3,000`) | **89.97%** | **90.45%** | 74.86% | 81.92% | **3.45%** | **0.9253** |
| **Ours (Measured)** — TrackPhish Enhanced + Rule Guards (`make_url_decision`, offline) | 30k PhiUSIIL subset (`test.csv`, `n=3,000`) | **89.97%** | 90.24% | **75.08%** | **81.97%** | 3.54% | 0.9252 |

---

## 2. Confusion Matrices (`n = 3,000`, Test Split Only)

| Model | True Negatives (TN) | False Positives (FP) | False Negatives (FN) | True Positives (TP) |
|---|---:|---:|---:|---:|
| **Baseline: TF-IDF Char N-grams + LR** | 2,089 | 0 | 7 | 904 |
| **TrackPhish Paper Teacher (`aux_dim=0`)** | 2,008 | 81 | 230 | 681 |
| **TrackPhish Enhanced Teacher (`aux_dim=6`, model-only)** | 2,017 | 72 | 229 | 682 |
| **TrackPhish Enhanced + Rule Guards (`make_url_decision`, offline)** | 2,015 | 74 | 227 | 684 |

Visual plots saved in `ml_pipeline/artifacts/reports/`:
- `ml_pipeline/artifacts/reports/training_curves.png`
- `ml_pipeline/artifacts/reports/confusion_matrix.png`
- `ml_pipeline/artifacts/reports/roc_curve.png`
- `ml_pipeline/artifacts/reports/metrics.json`

---

## 3. Honest Technical Analysis of Gaps & Findings

1. **Enhanced Teacher vs. Paper Teacher (`+0.34%` Acc, `+0.51%` F1, `+0.0061` ROC-AUC, `-0.43%` FPR):**
   Integrating the 6-dimensional auxiliary risk branch (lexical risk, homoglyph score, free-host score, brand spoof flag, IP host flag, normalized domain Shannon entropy) consistently improves every metric over the pure embedding Paper Teacher (`89.97%` vs `89.63%` accuracy, `9` fewer false positives).

2. **Why Our Teacher Models (`89.63%` / `89.97%`) Differ From the IEEE Paper's Reported `95.41%`:**
   - **Dataset Size & Source:** Our teacher models were trained on `24,000` URLs from a `30,000`-URL stratified subset of **UCI PhiUSIIL** (2024), whereas the paper trained on ~`97,573` URLs (`80%` of `121,966` URLs) from PhishTank, OpenPhish, Alexa, and Common Crawl.
   - **Aggressive Stopword & Delimiter Stripping:** In compliance with the abstract's preprocessing pipeline, `URLSanitizer` removes `http`, `https`, `www`, `com`, `html`, `php`, `index` and structural delimiters (`.`, `/`, `:`, `-`, `?`, `=`) before embedding extraction. Across the 24,000 training URLs, this leaves an average of only **2.38 tokens per URL**, discarding scheme (`http` vs `https`) and `www`/TLD cues that strongly distinguish benign vs. malicious hosts in PhiUSIIL.
   - **Frozen Distilled Transformers + PCA Compression:** To fit a CPU-only 7.4 GB RAM laptop (with Colab T4 GPU extraction), embeddings come from frozen `distilbert-base-uncased`, `distilroberta-base`, and `distilgpt2` compressed via training-only covariance PCA (`3 × 768 → 128` dims; retaining `61.82%`, `73.22%`, and `97.42%` variance respectively), rather than task-fine-tuned full `BERT`/`RoBERTa`/`GPT-2` encoders.
   - **Pure Neural Verdict (`rule_override_applied: false`):** No heuristic post-processing or rule overrides were used here.

3. **Why the Simple TF-IDF Char N-gram + Logistic Regression Baseline Achieves `99.77%` on PhiUSIIL:**
   - Unlike the stopword-filtered neural tokenizer, `TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5))` inspects the **entire raw URL string**—including `https://` vs `http://`, `www.`, `.com`, `.gq`, hyphens, and character-level URL structure. Because PhiUSIIL benign URLs predominantly start with `https://www.` while phishing URLs exhibit distinct protocol/TLD/character distributions, character n-grams capture dataset-level surface markers that stopword removal intentionally discards.

4. **Effect of Phase 6 Security Guards (`make_url_decision`, Without vs. With Guards on `test.csv`):**
   - Adding offline rule overrides (`HomoglyphGuard`, `FreeHostAnalyzer`, `LexicalEntropyAnalyzer`, with `enable_short_url_expansion=False` so offline evaluation never contacts external URLs) triggered **`4` overrides** (`+4` overridden to phishing, `0` overridden to legitimate) across all `3,000` test URLs:
     - **True Positives Caught (`+2` TP, `FN: 229 -> 227`):** Caught raw-IP (`http://104.196.190.189/din.php`) and Punycode/IDN (`http://xn--steuerkanzleikln-zwb.de/`) phishing URLs where the neural model alone scored `< 0.50` (`0.445` and `0.421`), lifting Recall (`74.86% -> 75.08%`) and F1 (`81.92% -> 81.97%`).
     - **False Positives Introduced (`+2` FP, `FPR: 3.45% -> 3.54%`):** Flagged 2 legitimate venue URLs containing `"wellsfargo"` (`wellsfargocenterphilly.com`, `wellsfargocenterarts.com`).
     - **Diagnostic Fix Applied During Phase 6:** Initial guard testing revealed `9` phishing URLs hosted on `docs.google.com` were wrongly whitelisted by `.endswith(".google.com")` in the authoritative brand exemption even though the neural model scored them `1.0`. Moving user-content cloud subdomains (`docs.google.com`, `drive.google.com`, `script.google.com`, `storage.googleapis.com`, `forms.office.com`) into `KNOWN_FREE_HOSTS` and restricting authoritative exemptions to exact/`www.` domains eliminated all `9` false negatives.
     - **Note on Zero-Day Synthetics vs. PhiUSIIL:** UCI PhiUSIIL's 2024 URLs contain relatively few Cyrillic/Arabic/CJK homoglyphs or shortener redirects, so the rule guards primarily demonstrate defense-in-depth on targeted zero-day spoofs and IDNs (`tests/test_guards_and_decision.py`) while nudging held-out test F1 from `81.92%` to `81.97%`.

---

## 4. Model Size, Knowledge Distillation & Inference Latency (Phase 7)

All 4 variants below were benchmarked on CPU using the distilled student checkpoint (`T=3.0`, `alpha=0.6`, best epoch `3`, `val_loss=2.9482`, `val_acc=91.00%`):
- **Model-Only Latency:** `20` warm-up runs followed by **`200` single-URL forward runs** on CPU (`batch=1`, pre-extracted `[1, 128, 428]` + `[1, 6]` tensor).
- **End-to-End Single-URL Latency:** Measured separately across **`5` held-out test URLs** after `1` warm-up URL without feature caching (`URLSanitizer` + offline guards + `StaticEmbeddingExtractor` + sequential `ContextualTransformerExtractor(keep_models_loaded=False)` + model pass).
- **Test-Split Accuracy & F1:** Measured on all `3,000` URLs of `data/processed/test.csv` (`threshold=0.50`, model-only, `rule_override_applied: false`).

| Model Variant | Artifact Size (MB / Bytes) | Params | Model Avg (ms) | Model p95 (ms) | E2E Avg (ms) | E2E p95 (ms) | Test Acc | Test F1 | FPR | ROC-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Enhanced Teacher (PyTorch)** (`trackphish_teacher_enhanced.pt`) | `1.9173 MB` (`2,010,479 B`) | `500,619` | `14.587` | `18.068` | `3,597.96` | `3,917.59` | 89.97% | 81.92% | 3.45% | 0.9253 |
| **Distilled Student (PyTorch)** (`trackphish_student.pt`) | `0.3413 MB` (`357,913 B`) | `88,583` | `5.904` | `9.940` | `3,593.57` | `3,913.89` | **90.53%** | **82.95%** | 3.06% | **0.9264** |
| **Distilled Student (ONNX FP32)** (`trackphish_student.onnx`) | `0.3396 MB` (`356,097 B`) | `88,583` | **`2.401`** | **`3.664`** | **`3,593.40`** | **`3,913.81`** | **90.53%** | **82.95%** | 3.06% | **0.9264** |
| **Distilled Student (ONNX INT8)** (`trackphish_student_int8.onnx`) | **`0.0902 MB`** (`94,570 B`) | `88,583` | `4.005` | `9.454` | `3,606.68` | `3,913.83` | 90.43% | 82.66% | **2.87%** | 0.9209 |

### Key Distillation, Parity & Bottleneck Findings
1. **Parity Verification (`100` test URLs):** ONNX Runtime FP32 matches PyTorch to `3.81e-6` max logit difference (`1.50e-7` max probability difference, strictly `< 1e-3`). Dynamic `QUInt8` INT8 quantization compresses the student to **`0.0902 MB`** (**21.3× smaller** than the Teacher `.pt`, **3.77× smaller** than FP32 ONNX) while retaining **`90.43%`** accuracy and **`2.87%`** FPR.
2. **Distillation Generalization (`+0.56%` Acc, `+1.03%` F1 over Teacher):** Training the 88.6k-parameter student with `DistillationLoss` (`T=3.0`, `alpha=0.6`) regularizes against overfitting and improves test F1 from `81.92%` (Teacher) to **`82.95%`** (PyTorch / ONNX FP32 Student).
3. **Model Latency vs. End-to-End Bottleneck:** Distilling + exporting to ONNX speeds up pure classifier inference up to **6.08×** (`14.587 ms -> 2.401 ms` in ONNX FP32; `4.005 ms` in ONNX INT8, where runtime `DynamicQuantizeLinear` + `ConvInteger` overhead slightly exceeds FP32 AVX2 speed on small batch-1 tensors). Separately, end-to-end uncached latency on CPU is **~3.59–3.61 s** because sequential transformer loading/extraction accounts for **`3,577.40 ms`** (`99.5%` of total runtime), compared with `8.36 ms` for URL sanitization/guards and `6.70 ms` for Word2Vec/FastText/GloVe extraction.

Full raw timing records are saved in [`ml_pipeline/artifacts/reports/distillation_benchmark.json`](ml_pipeline/artifacts/reports/distillation_benchmark.json).
