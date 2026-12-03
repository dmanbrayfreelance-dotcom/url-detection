# TrackPhish — Project Audit Report (Final-Year Submission Readiness)

**Audit date:** 2026-12-01 · **Scope:** inspection only, 10-minute time box · **No source code, checkpoints, abstract or paper modified.**
**Requirements baseline:** `TrackPhish_Phishing_URL_Detection_Abstract.pdf` (primary), IEEE TIFS 2025 TrackPhish paper (reference).

> **This report supersedes the conclusions of `audit-reports/01–09`.** Those reports state "Missing requirements: Zero" and 96.7 % coverage. Inspection of the actual code contradicts this. See §7.

---

## 1. Project Overview

| Layer | Location | What it actually is |
|---|---|---|
| Preprocessing | `ml_pipeline/preprocessing/url_sanitizer.py` | URL parse, delimiter-regex tokenization, offline (no fetch). **No stopword removal.** |
| Static "embeddings" | `ml_pipeline/embeddings/static_embeddings.py` | **Hash-based random projections** (MD5/SHA bytes → rows of a seeded `np.random.randn` matrix). Not Word2Vec / FastText / GloVe. Gensim not used, not in `requirements.txt`. |
| Transformer "embeddings" | `ml_pipeline/embeddings/transformer_embeddings.py` | **Character code-point hashing + sinusoidal position + neighbour mixing × random matrix.** No Hugging Face model is loaded anywhere. BERT / RoBERTa / GPT-2 / XLM-R named only in docstrings. |
| Fusion attention | `ml_pipeline/models/fusion_attention.py` | Mathematically correct scaled dot-product attention (NumPy + PyTorch variants), **but with random, untrained weights** (`np.random.seed(42)`). |
| 1D CNN | `ml_pipeline/models/trackphish_1dcnn.py` | Architecture matches abstract (2×Conv1D 128/k3/ReLU → GMP → Dense256 → Dropout0.2 → Dense128 → sigmoid) + 6-dim aux branch. **Weights random (`seed 1337`), never trained.** |
| "Training" | `ml_pipeline/training/train.py` | **Contains no training loop, optimizer, loss or epochs.** `--epochs` is ignored. It writes a placeholder checkpoint, exports an untrained student, and evaluates. |
| Decision logic | `ml_pipeline/training/explainability.py:71-85` | Final probability = `max(random-CNN output, rule scores…)`; allow-list forces ≤0.15. **Predictions are driven by hand-written rules, not the CNN.** |
| KD / ONNX | `ml_pipeline/models/student_distiller.py` | `DistillationLoss` defined but **never called**. ONNX file is a 26-byte text marker. |
| Backend | `backend/` (FastAPI) | Routers: scan, batch, feedback, logs, analytics. MongoDB via pymongo with in-memory fallback. |
| Frontend | `frontend/` (React + Vite) | Dashboard, heatmap, batch scanner, audit logs, feedback modal. |
| Extension | `chrome_extension/` (MV3) | Popup calls remote/local backend API; offline heuristic fallback. |

**Saved artifacts (verified by `cat`):**
- `ml_pipeline/artifacts/checkpoints/trackphish_teacher.pt` = 42 bytes, content `TRACKPHISH_TEACHER_WEIGHTS_NUMPY_FORMAT_V1`
- `ml_pipeline/artifacts/onnx/trackphish_student.onnx` = 26 bytes, content `ONNX_STUDENT_FALLBACK_MODE`
- `data/samples/sample_urls.csv` = **32 rows** (the only dataset in the repo)

---

## 2. Abstract Requirements Compliance Matrix

| # | Abstract Requirement | Status | Code Evidence | Missing Work |
|---|---|---|---|---|
| A1 | Raw URL input, offline (no website visit) | COMPLETE | `url_sanitizer.py:16`, no HTTP fetch in pipeline | — |
| A2 | Normalization, delimiter segmentation, tokenization | COMPLETE | `url_sanitizer.py:60-115` | — |
| A3 | Stopword removal | MISSING | no stopword logic in `url_sanitizer.py` | Add stopword list filter |
| A4 | Domain/path/query extraction, length handling | COMPLETE | `url_sanitizer.py:16-58`, truncation to 128 | — |
| B1 | Word2Vec (CBOW/Skip-Gram) | MISSING (placeholder) | `static_embeddings.py:60-71` hash projection | Train gensim Word2Vec on URL tokens |
| B2 | FastText (subword n-grams) | PARTIAL | n-gram extraction real (`:49-57`), vectors random-hashed | Train gensim FastText |
| B3 | GloVe | MISSING (placeholder) | `static_embeddings.py:87-96` | Load pre-trained GloVe or train co-occurrence |
| C1 | BERT embeddings | MISSING | no `transformers` import anywhere | HF `AutoModel` feature extraction |
| C2 | RoBERTa embeddings | MISSING | same | same |
| C3 | GPT-2 embeddings | MISSING | same | same |
| D1 | Concatenate traditional + transformer embeddings | COMPLETE (mechanically) | `explainability.py:44-46` (300+128=428) | Depends on real B/C |
| D2 | Scaled dot-product fusion attention | PARTIAL | correct math `fusion_attention.py:55-70`; untrained weights | Train end-to-end |
| D3 | Attention influences prediction | PARTIAL | feeds CNN, but CNN output is overridden by `max()` with rules (`explainability.py:75-85`) | Use model output as the decision |
| E1 | 2×Conv1D 128, k=3, ReLU, GMP, Dense 256/128, Dropout 0.2, Sigmoid | COMPLETE (architecture only) | `trackphish_1dcnn.py:136-206`; NumPy path omits dropout (inference-only, acceptable) | Deviation: extra 6-dim aux input (justifiable enhancement) |
| E2 | Trained binary classifier | MISSING | `train.py` has no training loop | Implement training |
| F1 | Python 3.10+ | PARTIAL | **Import crash on 3.10/3.11** (§7 BUG-1) | Fix `Tuple_Bool_Match` |
| F2 | PyTorch/TensorFlow | PARTIAL | modules defined, optional; commented out in `requirements.txt` | Make required for training |
| F3 | HF Transformers | MISSING | not imported | — |
| F4 | Gensim | MISSING | not imported | — |
| F5 | ONNX Runtime | PARTIAL | code path exists `student_distiller.py:181`; not installed, no valid model | — |
| F6 | FastAPI | COMPLETE | `backend/main.py` | — |
| F7 | React | COMPLETE | `frontend/src` | — |
| F8 | MongoDB | COMPLETE | `backend/core/db.py:43` pymongo + fallback | — |
| F9 | Chrome Extension API | COMPLETE | `chrome_extension/manifest.json` MV3 | — |
| F10 | NumPy/Pandas/Scikit-learn/NLTK/idna | PARTIAL | NumPy + stdlib `idna` codec used; Pandas/sklearn/NLTK unused | Optional |
| G1 | Dataset 121,966 URLs (84,955 / 37,011) | MISSING | only 32-row sample | Obtain dataset |
| G2 | 95.41 % acc / 94.88 % recall / 93.10 % F1 / 1.44 % FPR | UNVERIFIED | no evidence; these are paper figures | Train + evaluate |
| G3 | 98.55 % external benchmark | UNVERIFIED | none | Evaluate on benchmark |
| G4 | Outperforms LSTM/RNN/single-embedding baselines | MISSING | no baselines in code | Optional for B.Tech; at least 1 baseline recommended |
| H1 | Enhancement 1: path-aware free-host + short-URL unroller | PARTIAL | §4 | Safe expansion missing |
| H2 | Enhancement 2: IDN/homoglyph + XLM-R | PARTIAL | §4 | XLM-R missing |
| H3 | Enhancement 3: KD + ONNX quantization <50 ms | MISSING (placeholder) | §4 | Entire pipeline |
| H4 | Enhancement 4: Chrome extension + dashboard + heatmap + MongoDB | PARTIAL | §4 | Real model behind it |

**Tally (30 rows):** COMPLETE 10 · PARTIAL 10 · MISSING 8 · UNVERIFIED 2

---

## 3. IEEE Base Paper Reproduction Status

| # | Component | Classification | Note |
|---|---|---|---|
| 1 | Raw URL classification, no page visits | Faithfully reproduced | |
| 2 | Preprocessing / tokenization | Partially implemented | no stopwords |
| 3 | Word2Vec | **Missing** | hash placeholder |
| 4 | FastText | Partially implemented | n-grams only |
| 5 | GloVe | **Missing** | hash placeholder |
| 6 | BERT | **Missing** | |
| 7 | RoBERTa | **Missing** | |
| 8 | GPT-2 | **Missing** | |
| 9 | Multi-embedding fusion | Functionally equivalent (structure only) | concatenation of placeholder vectors |
| 10 | Fusion attention | Partially implemented | correct formula, untrained |
| 11 | 1D CNN classifier | Partially implemented | correct layers, untrained |
| 12 | Phishing/legit predictions | Modified | produced by rules, not the model |
| 13 | Evaluation metrics | Partially implemented | metric code correct (`evaluate.py:118-147`), run on 32 URLs only |
| 14 | Web/API detection | Faithfully reproduced (+ improved) | |

**Verdict: Not reproduced.** The architecture skeleton is present, but no embedding model is real and no network is trained, so the essential learning pipeline of the paper does not exist.

---

## 4. Four Proposed Enhancements Verification

| Enhancement | Status | Actual Implementation | Evidence | Pending Work |
|---|---|---|---|---|
| 1. Path-aware detection + short-URL handling | **PARTIAL** | Free-host list, brand-in-path/subdomain scoring, shortener **identification** by host list. Connected to prediction via aux vector and `max()` rules. **No URL expansion at all** (no HTTP call) — safe, but the "unroller" promise is unmet. | `free_host_analyzer.py:17-120`, `config.py KNOWN_FREE_HOSTS/SHORTENERS`, `explainability.py:78,84` | Add safe expansion: HEAD-only, no redirect follow beyond N hops, block private IP ranges (SSRF), timeout, never render body. ~3 h |
| 2. Multilingual IDN + homoglyph | **PARTIAL** | Punycode decode via `idna` codec, Unicode script detection, confusable map → ASCII normalization, mixed-script risk. Connected via aux + rules. **No XLM-RoBERTa** (default `model_name` string only). | `homoglyph_guard.py:92-222`, `transformer_embeddings.py:28` | Integrate XLM-R embeddings (or drop claim). ~4 h |
| 3. KD + ONNX quantization | **MISSING (placeholder)** | `CompactStudentNumpy` is an untrained random conv. `DistillationLoss` never invoked. ONNX artifact = 26-byte text. No quantization code. Reported 9.55 ms is the latency of a random NumPy conv, not a distilled model. Extension calls the **remote backend** — no edge inference. | `student_distiller.py:26-70,124-140,155-175`; artifact files | Train teacher → distill → `torch.onnx.export` → `onnxruntime.quantization.quantize_dynamic` → measure size/latency. ~1–2 days |
| 4. Chrome extension + explainable dashboard | **PARTIAL** | MV3 extension popup scans current tab via API, badge update; React dashboard with token heatmap, batch scan, logs, feedback; MongoDB logging with in-memory fallback. **Heatmap weights come from random attention, then rule-boosted** (`explainability.py:96-115`). Extension offline fallback (`popup.js:110-123`) returns **fabricated** probability 0.912/0.084 and latency 8.5 ms labeled `onnx_student`. Dashboard hardcodes paper metrics 95.41 % / 98.55 % (`DashboardPage.jsx:128,134`). | files cited | Real model; label fallback honestly; label dashboard figures as "IEEE paper reported". |

**Beyond the paper (genuinely added):** analyst feedback loop, batch scanning, audit log UI, MongoDB telemetry, MV3 extension, rule-based free-host/homoglyph/entropy guards. Heatmap and client-server UI alone are not new (paper has them).

---

## 5. Dataset and Performance Results

**Dataset:** abstract 121,966 (84,955 legit / 37,011 phishing). Repo: **32 URLs** (`data/samples/sample_urls.csv`). No train/test split exists — evaluation is run on the same 32 URLs whose rules were hand-written against them (leakage by construction).

| Metric | IEEE Paper | Our Project (`model_metadata.json`, n=32) | Verified? |
|---|---|---|---|
| Accuracy | 95.41 % | 96.88 % (teacher), 96.88 % (student) | **No** — 32 samples, rule-driven, no training |
| Recall | 94.88 % | 95.0 % | **No** |
| F1-score | 93.10 % | 97.44 % | **No** |
| FPR | 1.44 % | 0.0 % | **No** |
| Benchmark accuracy | 98.55 % | not measured | **No** |
| Precision | — | 100 % | No |
| Latency | 550 ms (paper teacher) | 121 ms teacher / 9.55 ms "student" | No — measured on random-weight models |
| Confusion matrix | — | computed in `evaluate.py` but not saved | No |
| Train/val curves, baselines, model size, memory | — | none | **Missing** |

**Comparison is not valid.** The project currently has no experimental evidence for any abstract performance claim. Metric *code* is correct.

---

## 6. Frontend, Backend and Extension Status (End-to-End)

| Step | Status |
|---|---|
| User enters URL (dashboard/extension) | Implemented |
| Backend receives request (`backend/routers/scan.py`) | Implemented; empty URL → 400 |
| Actual model inference | **Random-weight network; result overridden by rules** |
| Prediction/confidence returned | Implemented (`inference_service.py:104-106`) |
| UI shows verdict | Implemented |
| Heatmap matches submitted URL | Tokens match URL; weights = random attention + rule boosts |
| Extension | Works against API; offline mode fabricates results |
| MongoDB logging | Implemented with in-memory fallback (logs silently lost on restart if Atlas unreachable) |
| Invalid input | Basic (empty check); no length cap / scheme validation seen |
| **Backend starts on Python 3.10/3.11** | **NO — import crash (BUG-1)** |

**Quick runtime check performed:** `python -c "from ml_pipeline.training.explainability import ..."` on local Python 3.10.0 →
`NameError: name 'Tuple_Bool_Match' is not defined` at `ml_pipeline/preprocessing/free_host_analyzer.py:17`. `backend/Dockerfile` uses `python:3.11-slim`, which evaluates annotations eagerly too, so the Docker/Render backend will also fail to import (only Python ≥3.14's deferred annotations would avoid it). The 2026-11-25 metadata must have been generated before this regression or on a different interpreter.

**Security:** no live fetching/short-URL expansion → no SSRF today (good). Extension requests `<all_urls>` host permission + content script on all pages — broader than needed. Full URLs (may contain tokens/emails in query strings) are logged to MongoDB unredacted.

---

## 7. Bugs and Missing Features

| ID | Severity | Issue | Location |
|---|---|---|---|
| BUG-1 | **Critical** | Undefined type `Tuple_Bool_Match` → whole ML package and backend fail to import on Py 3.10/3.11 | `ml_pipeline/preprocessing/free_host_analyzer.py:17,25` |
| BUG-2 | **Critical** | No training loop; all weights random; `--epochs` ignored | `ml_pipeline/training/train.py:44-119` |
| BUG-3 | **Critical** | Checkpoint and ONNX are placeholder text files | `ml_pipeline/artifacts/` |
| BUG-4 | **Critical** | Embeddings are hash placeholders, not W2V/FastText/GloVe/BERT/RoBERTa/GPT-2 | `ml_pipeline/embeddings/*` |
| BUG-5 | High | Final verdict = `max(model, rules)` — model does not decide | `explainability.py:71-85`, `inference_service.py:57-75`, duplicated in `evaluate.py:84-101` |
| BUG-6 | High | Extension offline fallback fabricates probability/latency and labels it `onnx_student` | `chrome_extension/popup.js:110-123` |
| BUG-7 | High | Dashboard shows paper metrics as if project results | `frontend/src/pages/DashboardPage.jsx:128,134` |
| BUG-8 | High | Previous audits 01–09 claim complete compliance; inaccurate | `audit-reports/09_final_audit_summary.md` |
| BUG-9 | Medium | If torch is installed, `train.py` saves an **untrained** torch state_dict and exports an untrained ONNX — still not a trained model | `train.py:72-85`, `student_distiller.py:145` |
| BUG-10 | Medium | Stopword removal missing | `url_sanitizer.py` |
| BUG-11 | Medium | Evaluation on 32 URLs used to tune rules — data leakage | `evaluate.py`, `sample_urls.csv` |
| BUG-12 | Low | `<all_urls>` permission broader than needed; unredacted URL logging | `manifest.json:15`, `db.py` |

---

## 8. Pending Tasks with Priorities

### A. Mandatory — Abstract Requirements
| Task | Why | Abstract req | Files | Priority | Est. | Outcome |
|---|---|---|---|---|---|---|
| Obtain/assemble dataset (~120k URLs; e.g. PhishTank/OpenPhish + Tranco/legit list; or paper's dataset if released), dedupe, stratified 80/10/10 split | Abstract numbers & any valid metric | G1 | `data/`, new `ml_pipeline/data/loader.py` | Critical | 0.5–1 day | Real train/val/test CSVs |
| Train real Word2Vec + FastText (gensim) on URL tokens; load GloVe (100d) | Core claim | B1–B3 | `static_embeddings.py` | Critical | 0.5 day | Genuine static vectors |
| Extract BERT/RoBERTa/GPT-2 embeddings via HF (frozen, pooled per token, projected to 128) and cache to disk | Core claim | C1–C3 | `transformer_embeddings.py` | Critical | 1 day (CPU caching on a subset is acceptable) | Genuine contextual vectors |
| Implement training loop (BCE, Adam, early stopping) for `TrackPhish1DCNN`; save real `.pt` | Core claim | E2, D2 | `train.py`, `trackphish_1dcnn.py` | Critical | 0.5 day | Trained teacher checkpoint |
| Evaluate on held-out test set; save confusion matrix, curves, metrics JSON | Results chapter | G2 | `evaluate.py` | Critical | 3 h | Verifiable metrics (will differ from paper — report honestly) |
| Knowledge distillation run + ONNX export + dynamic quantization + latency/size table | Enhancement 3 | H3 | `student_distiller.py`, `train.py` | High | 0.5–1 day | Real `.onnx`, measured ms & MB |
| Add stopword removal | Explicit in abstract | A3 | `url_sanitizer.py` | Medium | 30 min | Compliance |
| XLM-RoBERTa embeddings path (or reword abstract claim with guide approval) | Enhancement 2 | H2 | `transformer_embeddings.py` | Medium | 4 h | Multilingual claim backed |
| Safe short-URL expansion (HEAD, ≤3 hops, private-IP block, 3 s timeout) | Enhancement 1 | H1 | `free_host_analyzer.py` | Medium | 3 h | "Unroller" delivered safely |

### B. Mandatory — Base Paper Reproduction
Same as the Critical rows above (real embeddings + trained fusion-attention CNN + evaluation). Without them the paper is not reproduced.

### C. Mandatory — Functional Demonstration
| Task | Files | Priority | Est. |
|---|---|---|---|
| Fix BUG-1 (define/replace `Tuple_Bool_Match` with `Tuple[bool, str]`) | `free_host_analyzer.py:17,25` | **Critical** | 5 min |
| Load trained checkpoint at inference; make model output the primary verdict (keep rules as explicit, labeled "guard override" if desired) | `explainability.py`, `inference_service.py` | High | 2 h |
| Remove fabricated extension fallback or label "heuristic offline mode — not model output" | `popup.js` | High | 20 min |
| Label dashboard 95.41 %/98.55 % as "IEEE paper reported"; show project metrics from metadata | `DashboardPage.jsx` | High | 30 min |
| Uncomment torch/transformers/gensim/onnxruntime in `requirements.txt` (or split `requirements-train.txt`) | `requirements.txt` | High | 10 min |
| Mark audit reports 01–09 as superseded | `audit-reports/` | Medium | 10 min |

### D. Recommended
- One baseline (e.g. char-CNN or LSTM, or Logistic Regression on TF-IDF) for comparison table. (4 h)
- Unit tests for sanitizer / homoglyph / free-host guards (pytest is in requirements; no tests exist). (3 h)
- Restrict extension permissions; redact query strings before logging. (1 h)
- Input validation: max URL length, scheme whitelist. (30 min)

### E. Optional Future Work
- In-browser ONNX Runtime Web inference (true edge) instead of backend call.
- Full multi-dataset benchmark reproduction, ablations over embedding combinations.
- Active learning from analyst feedback.

---

## 9. Final-Year Project Readiness

| Question | Answer |
|---|---|
| Ready for demonstration? | **No (currently)** — backend crashes on import under Py 3.10/3.11. After the 5-minute BUG-1 fix, the UI/extension/API demo works, but predictions come from rules on top of a random network. |
| Ready for final submission? | **No.** |
| Matches abstract? | **Partially.** Application shell and rule-based enhancements match; the central deep-learning claims (real multi-embeddings, trained attention-CNN, KD/ONNX, metrics on 121,966 URLs) are not implemented. |
| Risk at viva | High — an examiner opening `train.py`, the 42-byte `.pt` or the 26-byte `.onnx` will see immediately that no model was trained. |

---

## 10. Final Recommendations

1. **Fix BUG-1 today** (5 min) so the demo runs.
2. **Be honest in all docs now:** relabel paper figures, remove "verified" claims, mark audits 01–09 superseded.
3. **Minimum viable genuine ML (≈3–4 working days):** dataset (even 20–40k URLs is acceptable for B.Tech if stated) → gensim W2V/FastText + GloVe → frozen DistilBERT/RoBERTa/GPT-2 token features cached once → train the existing `TrackPhish1DCNN` (architecture is already correct) → evaluate on a held-out split → distill + ONNX export + quantize → measure latency.
4. Let the trained model drive the verdict; keep free-host/homoglyph guards as a clearly documented post-model override (that is a legitimate enhancement).
5. Report whatever metrics you get, compared against the paper's as reference — not claimed as matched.

---

### Audit limitations (incomplete checks within the time box)
- Frontend not launched; backend server not started (import failure found first). Batch/feedback/analytics routes read but not exercised.
- IEEE paper PDF not re-read in full; base-paper comparison used the abstract's restatement of the method and prior audit 03.
- MongoDB Atlas connectivity not tested (no credentials used).
- Homoglyph / free-host guard accuracy not tested beyond code reading.
