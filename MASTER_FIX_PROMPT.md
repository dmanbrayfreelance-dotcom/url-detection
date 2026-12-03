# MASTER PROMPT — TRACKPHISH: FIX ALL AUDIT ISSUES AND MAKE THE PROJECT DELIVERABLE

> Paste everything below this line into the Antigravity agent.

---

## ROLE

Act as a Senior Deep Learning Engineer, Full-Stack Developer and B.Tech Final-Year Project Mentor.

**Project:** TrackPhish: A Multi-Embedding Attention-Enhanced 1D CNN Model for Phishing URL Detection
**Base paper:** IEEE Transactions on Information Forensics and Security (TIFS), 2025
**Repository:** the current workspace (`url-detection`)

## GOAL

This is a **B.Tech final-year major project, not a research publication.** The goal is:

1. **Reproduce the base paper's pipeline for real:** URL preprocessing → Word2Vec + FastText + GloVe + BERT + RoBERTa + GPT-2 embeddings → scaled dot-product fusion attention → 1D CNN → phishing/legitimate prediction, **trained on real data**.
2. **Make our four abstract enhancements actually work:**
   - Path-aware free-hosting guard + safe short-URL expansion
   - IDN/Punycode homoglyph defense + XLM-RoBERTa embeddings
   - Knowledge distillation + ONNX export + quantization (<50 ms inference)
   - Chrome extension + explainable React dashboard + MongoDB logging
3. **Report honest results.** Whatever we get is fine. We do **not** need to beat or match the paper's 95.41%.

Do **not** chase publication-level novelty, large hyperparameter searches, or re-running every experiment in the paper.

## REQUIRED READING BEFORE STARTING

1. `audit-reports/PROJECT_AUDIT_REPORT.md`: the latest audit, and **the source of truth for what is broken**.
2. `TrackPhish_Phishing_URL_Detection_Abstract.pdf`: the requirements document.
3. `TrackPhish_Phishing_URL_Detection_ ieee paper.pdf`: the method reference.
4. `README.md` and `PROJECT_OVERVIEW.md`.

Audit reports `01`–`09` in `audit-reports/` are **inaccurate** (they claim everything is complete). Do not trust them.

## KEY FACTS FROM THE AUDIT (verify each one yourself before fixing it)

| ID | Problem | Location |
|---|---|---|
| BUG-1 | `Tuple_Bool_Match` is undefined, so the ML package and backend crash on import on Python 3.10/3.11 | `ml_pipeline/preprocessing/free_host_analyzer.py:17,25` |
| BUG-2 | No training loop; `--epochs` is ignored; all weights are random from fixed seeds | `ml_pipeline/training/train.py`, `ml_pipeline/models/*.py` |
| BUG-3 | `trackphish_teacher.pt` (42 bytes) and `trackphish_student.onnx` (26 bytes) are placeholder text files | `ml_pipeline/artifacts/` |
| BUG-4 | All embeddings are hash-based placeholders; no Gensim or Hugging Face is used | `ml_pipeline/embeddings/static_embeddings.py`, `transformer_embeddings.py` |
| BUG-5 | Final verdict is `max(random CNN, rules)`; the rules decide, not the model. The logic is duplicated in three places | `ml_pipeline/training/explainability.py:71-85`, `backend/services/inference_service.py:57-75`, `ml_pipeline/training/evaluate.py:84-101` |
| BUG-6 | The extension's offline fallback fabricates probability and latency and labels them `onnx_student` | `chrome_extension/popup.js:110-123` |
| BUG-7 | The dashboard hardcodes the paper's 95.41% / 98.55% as if they were our results | `frontend/src/pages/DashboardPage.jsx:128,134` |
| BUG-8 | Audits 01–09 overstate completeness | `audit-reports/01..09` |
| BUG-9 | Torch, Transformers and ONNX Runtime are commented out of requirements; Gensim is not listed | `requirements.txt` |
| BUG-10 | Stopword removal (promised in the abstract) is missing | `ml_pipeline/preprocessing/url_sanitizer.py` |
| BUG-11 | The dataset is only 32 URLs, there is no train/test split, and the rules were tuned on the same URLs they are evaluated on | `data/samples/sample_urls.csv` |
| BUG-12 | Extension requests `<all_urls>`; full URLs (with query strings) are logged unredacted | `chrome_extension/manifest.json`, `backend/core/db.py` |
| GAP-1 | No short-URL expansion at all | `ml_pipeline/preprocessing/free_host_analyzer.py` |
| GAP-2 | No XLM-RoBERTa | `ml_pipeline/embeddings/transformer_embeddings.py` |
| GAP-3 | Distillation loss is never used; no quantization | `ml_pipeline/models/student_distiller.py` |
| GAP-4 | No tests exist | — |

---

## WORKING RULES (MANDATORY)

1. **Checklist first.** Before writing any code, create `TASK_CHECKLIST.md` in the repo root containing every task below as a `- [ ]` checkbox, grouped by phase. Keep it updated as you go.
2. **Work phase by phase.** Never start a phase until the previous one is complete **and I have confirmed it**.
3. **A confirmation gate at the end of every phase.** Stop and give me:
   - the checkboxes completed in this phase
   - the files changed
   - the commands you ran and their **actual** output (tests, metrics, latency)
   - anything that failed or was skipped, and why

   Then ask: **"Phase N complete. Approve to continue to Phase N+1?"** Wait for my explicit "yes".
4. **Tick a checkbox only with evidence**: a command that ran successfully, a passing test, a generated file with a real size, or a screenshot or log. Never tick something because the code "should" work.
5. **No fabrication, ever.** No hardcoded metrics, mock predictions, fake latency, placeholder model files, or "fallback marker" files written in place of a real artifact. If something fails, report the failure.
6. **Ask before** downloading anything larger than 500 MB, installing new packages, running anything expected to take more than 30 minutes, or deleting files. Tell me the size and the expected time.
7. **Laptop-feasible.** Target hardware: Intel i5, 8–16 GB RAM, CPU only (Google Colab GPU is available if I agree). Design every heavy step to fit this hardware (see Phase 3).
8. **Do not change** the abstract PDF or the IEEE paper PDF. Do not commit or push unless I ask.
9. Keep the existing architecture and file layout wherever possible: fix what is there, don't rewrite the project.
10. Use a fixed random seed (42) everywhere, so results are reproducible.
11. **The project is finished only when every checkbox in `TASK_CHECKLIST.md` is ticked with evidence and I have approved the final phase.** Until then, never say "complete" or "done" for the project as a whole.

---

## PHASES AND TASKS

### PHASE 0 — Environment and baseline (no feature work)
- [ ] 0.1 Record the Python version, OS, RAM and CPU/GPU in `TASK_CHECKLIST.md`.
- [ ] 0.2 Create a virtual environment. Split dependencies into `requirements.txt` (backend runtime: fastapi, uvicorn, pymongo, numpy, onnxruntime, httpx…) and `requirements-train.txt` (torch CPU, transformers, gensim, scikit-learn, pandas, nltk, onnx, matplotlib). **Ask me before installing.**
- [ ] 0.3 Fix BUG-1. Prove it by importing every module in `ml_pipeline` and `backend` successfully.
- [ ] 0.4 Start the backend (`uvicorn backend.main:app`) and call `POST /api/v1/scan` once. Paste the response.
- [ ] 0.5 Add a `pytest` smoke test: the package imports, and `/health` (or the equivalent route) returns 200.
- **Gate 0 → wait for approval.**

### PHASE 1 — Dataset
- [ ] 1.1 **Ask me** which dataset to use. Offer these options:
  - (a) the paper's dataset, if I can provide it
  - (b) a public substitute: phishing URLs from PhishTank/OpenPhish/a Kaggle phishing-URL dataset, plus legitimate URLs from the Tranco list or the same Kaggle dataset
  - (c) a stratified subset of either (minimum about 20,000 URLs) if hardware is tight

  Write my choice down in the checklist.
- [ ] 1.2 Write `ml_pipeline/data/prepare_dataset.py`: load the data, normalize labels (1 = phishing, 0 = legitimate), strip whitespace, **remove exact duplicates and duplicates after normalization**, and drop invalid URLs.
- [ ] 1.3 Make a stratified 80/10/10 train/val/test split with seed 42. Save to `data/processed/{train,val,test}.csv` and add `data/processed/` to `.gitignore` if it is large.
- [ ] 1.4 **Leakage check:** confirm no URL appears in more than one split. Report the overlap count (it must be 0).
- [ ] 1.5 Write `data/DATASET_CARD.md` with sources, totals, the class distribution per split, the number of duplicates removed, and how it compares with the abstract's 121,966 / 84,955 / 37,011. Any difference is fine as long as it is stated honestly.
- [ ] 1.6 Keep `data/samples/sample_urls.csv` for demos only. It must **never** be used for reported metrics.
- **Gate 1 → wait for approval.**

### PHASE 2 — Preprocessing (abstract compliance)
- [ ] 2.1 Fix BUG-10: add stopword removal for URL-meaningless tokens (`www`, `http`, `https`, `com`, `html`, `php`, `index`, plus common English stopwords via NLTK or a small built-in list). Make it configurable and keep the original token positions so the heatmap still works.
- [ ] 2.2 Confirm normalization, delimiter segmentation, domain/path/query extraction and 128-token truncation/padding all still work.
- [ ] 2.3 Unit tests for the sanitizer: normal URLs, URLs without a scheme, IP hosts, `@` in the URL, very long URLs, Unicode/Punycode hosts, and empty input.
- [ ] 2.4 Build the token vocabulary from the **training split only**, and save it to `ml_pipeline/artifacts/vocab.json`.
- **Gate 2 → wait for approval.**

### PHASE 3 — Real embeddings (base-paper reproduction)
**Design constraint:** the full token-level 768-dimensional output for every URL from three transformers would need tens of GB. Use this laptop-feasible design and explain it in the README:

- [ ] 3.1 **Word2Vec** (Gensim, Skip-Gram or CBOW, 100-dim) trained on training-split URL tokens. Save to `artifacts/embeddings/word2vec.model`.
- [ ] 3.2 **FastText** (Gensim, 100-dim, character n-grams 3–6) trained on training-split tokens. Save to `artifacts/embeddings/fasttext.model`.
- [ ] 3.3 **GloVe**, 100-dim. Either load pre-trained `glove.6B.100d` (**ask before the ~350 MB download**) and back off to FastText vectors for unknown tokens, or train a small co-occurrence GloVe on the training tokens. Document which.
- [ ] 3.4 **BERT, RoBERTa and GPT-2** via Hugging Face (`bert-base-uncased`, `roberta-base`, `gpt2`, or the distilled versions `distilbert-base-uncased`, `distilroberta-base`, `distilgpt2` if CPU-bound; **ask me which**). Freeze the models. For each URL take the last hidden state (max 64 subword tokens), align subwords back to our URL tokens by averaging, then reduce each model to a fixed size (PCA fitted on the training split, or a frozen linear projection), so the three combined give **128 dims**. Cache as float16 `.npy`/memmap per split. Report the file sizes.
- [ ] 3.5 If CPU extraction is estimated at more than about 2 hours, **stop and ask** whether to (a) use Colab GPU, (b) use the distilled models, or (c) use a stratified subset. Record the decision.
- [ ] 3.6 Rewrite `static_embeddings.py` and `transformer_embeddings.py` to load these real models and caches. **Delete the hash-based placeholder code paths**, so that no fake fallback is possible.
- [ ] 3.7 Sanity check: nearest neighbours of `login`, `paypal` and `secure` in Word2Vec/FastText should be meaningful. Print them as evidence.
- [ ] 3.8 Final input tensor per URL: `[128 tokens × 428 dims]` (100 + 100 + 100 + 128). Assert the shape in a test.
- **Gate 3 → wait for approval.**

### PHASE 4 — Train the teacher (fusion attention + 1D CNN)
- [ ] 4.1 Keep the existing `TrackPhish1DCNN` (PyTorch) architecture: fusion attention → Conv1D(128, k=3, ReLU) ×2 → global max pooling → Dense 256 → Dropout 0.2 → Dense 128 → sigmoid. The 6-dimensional auxiliary risk input may stay as our documented enhancement; train **two variants**: (a) the paper's version without the aux input, and (b) the enhanced version with it.
- [ ] 4.2 Implement a real training loop in `ml_pipeline/training/train.py`: a Dataset/DataLoader over the cached embeddings, `BCEWithLogitsLoss` (with `pos_weight` for class imbalance), Adam (lr 1e-3, weight decay 1e-4), batch size 32–64, up to 10 epochs with early stopping on validation loss, and best-checkpoint saving. `--epochs` must actually control the number of epochs.
- [ ] 4.3 Save real checkpoints: `artifacts/checkpoints/trackphish_teacher_paper.pt` and `trackphish_teacher_enhanced.pt`. Report the file sizes; they must be in the MB range, not bytes.
- [ ] 4.4 Log per-epoch training and validation loss and accuracy to `artifacts/reports/training_history.json`, and plot `training_curves.png`.
- [ ] 4.5 Remove the old placeholder writes (`TRACKPHISH_TEACHER_WEIGHTS_NUMPY_FORMAT_V1`, `ONNX_STUDENT_FALLBACK_MODE`) and the random-weight NumPy inference classes. Inference must load trained weights, or **fail loudly** if they are missing.
- **Gate 4 → wait for approval.**

### PHASE 5 — Honest evaluation
- [ ] 5.1 Rewrite `ml_pipeline/training/evaluate.py` to evaluate on the **test split only**, using model output only (no rule override), at a threshold of 0.5.
- [ ] 5.2 Report accuracy, precision, recall, F1, FPR, ROC-AUC and the confusion matrix for: the paper variant, the enhanced variant, and the enhanced variant + rule guards (Phase 6).
- [ ] 5.3 One simple baseline for the comparison table, for example TF-IDF character n-grams + Logistic Regression, or a single-embedding (Word2Vec-only) CNN. **One baseline is enough.**
- [ ] 5.4 Save `artifacts/reports/metrics.json`, `confusion_matrix.png` and `roc_curve.png`.
- [ ] 5.5 Write `RESULTS.md` with a table of **Our result** against the **IEEE paper reported** values (95.41 / 94.88 / 93.10 / 1.44 / 98.55), clearly labelled, plus a short honest explanation of any gap (dataset difference, frozen transformers, CPU limits).
- [ ] 5.6 Regenerate `model_metadata.json` from real runs only.
- **Gate 5 → wait for approval.**

### PHASE 6 — Enhancements 1 and 2: path-aware and IDN guards
- [ ] 6.1 Refactor the duplicated decision logic (BUG-5) into **one** function, e.g. `ml_pipeline/inference/decision.py`. The model probability is the primary verdict. Rule guards may only apply a **documented, explicitly labelled override** (e.g. `"verdict_source": "model" | "guard_override"`, with the reason given). Use this one function in the explainability engine, the backend and the evaluator.
- [ ] 6.2 **Safe short-URL expansion (GAP-1)** in `free_host_analyzer.py`, used only when the host is a known shortener:
  - `HEAD` requests only, never `GET` of the body
  - follow redirects manually, at most 3 hops
  - 3-second timeout
  - resolve DNS and **block private, loopback, link-local and reserved IPs** at every hop (SSRF protection)
  - allow only http/https
  - never execute or render content
  - cache results
  - can be disabled through config (`ENABLE_SHORT_URL_EXPANSION`)

  The expanded URL is then scanned by the model. Write unit tests with mocked HTTP; **do not contact real phishing sites.**
- [ ] 6.3 Path-aware guard: confirm free-host platform detection plus brand/credential-keyword anomalies in the path and query on trusted root domains. Add tests, e.g. `sites.google.com/view/paypal-verify`, `user.github.io/microsoft-login`.
- [ ] 6.4 **XLM-RoBERTa (GAP-2):** add `xlm-roberta-base` (ask before the ~1.1 GB download) as an optional fourth contextual encoder for URLs whose host contains non-ASCII characters or Punycode, projected to the same 128-dim slot. If it is too heavy, ask whether to use it only for the IDN subset. Document the decision.
- [ ] 6.5 Homoglyph guard tests: Cyrillic `pаypal.com`, the Punycode form `xn--pypal-4ve.com`, Arabic and Chinese IDN examples, and mixed-script detection.
- [ ] 6.6 Evaluate the guards' effect: run test-split metrics with and without guard overrides and add both to `RESULTS.md`.
- **Gate 6 → wait for approval.**

### PHASE 7 — Enhancement 3: knowledge distillation and ONNX
- [ ] 7.1 Train the compact student (`StudentTrackPhishTorch`) with the existing `DistillationLoss` (temperature 3.0, α = 0.6), using soft labels from the trained enhanced teacher.
- [ ] 7.2 Export the student to `artifacts/onnx/trackphish_student.onnx` with `torch.onnx.export`. Verify with `onnx.checker`.
- [ ] 7.3 Dynamic INT8 quantization (`onnxruntime.quantization.quantize_dynamic`) to `trackphish_student_int8.onnx`.
- [ ] 7.4 Check that ONNX Runtime outputs match PyTorch within 1e-3 on 100 test URLs.
- [ ] 7.5 A benchmark script reporting, for the teacher (PyTorch), the student (PyTorch), the student ONNX FP32 and the student ONNX INT8:
  - model size (MB)
  - average and p95 single-URL latency (ms; 200 runs after warm-up, on this laptop's CPU)
  - test-split accuracy and F1

  Model latency and end-to-end latency (embedding extraction + model) must be reported **separately**. Be honest: if transformer embedding extraction dominates, say so, and state which part is under 50 ms.
- [ ] 7.6 The backend's `onnx_student` mode must load the real INT8 ONNX model; if it is missing, it fails with a clear error (no fallback to random weights).
- [ ] 7.7 Add the size and latency table to `RESULTS.md`.
- **Gate 7 → wait for approval.**

### PHASE 8 — Enhancement 4: backend, dashboard, extension, MongoDB
- [ ] 8.1 The backend loads the trained teacher and student once at startup. The `/scan` response includes `verdict_source`, `model_version`, and model latency vs total latency.
- [ ] 8.2 Input validation: maximum URL length (e.g. 2048), http/https only (or a missing scheme, which gets `http://` added), and clear 400 errors.
- [ ] 8.3 Privacy: redact query-string values (or store a hash) before logging to MongoDB; document it. MongoDB writes `scan_logs`, `feedback` and `batch_jobs`. If the in-memory fallback is in use, **show this visibly** in the health endpoint and the dashboard.
- [ ] 8.4 Heatmap: token weights must come from the trained model's attention. Rule-highlighted tokens may be shown, but as a **separate, labelled** overlay.
- [ ] 8.5 Fix BUG-7: the dashboard shows **our** metrics from `metrics.json` / an API endpoint, with the paper's figures in a separate card labelled "IEEE paper (reported)".
- [ ] 8.6 Fix BUG-6: remove the fabricated offline scan from `popup.js`. If the backend is unreachable, show "Backend unreachable — cannot scan". Optionally keep a clearly labelled "heuristic only, not model output" mode.
- [ ] 8.7 Fix BUG-12: reduce the extension permissions to `activeTab` and `storage`, plus the specific backend hosts. Remove `<all_urls>` and the global content script unless a feature truly needs them (and justify it if so).
- [ ] 8.8 Manual end-to-end test, with evidence (screenshots or logs):
  - the dashboard scans `https://www.google.com` and a phishing-looking URL from the **test split** (do not open it in a browser)
  - the heatmap renders
  - the logs page shows the scans
  - feedback can be submitted
  - batch scanning works
  - the extension popup scans the current tab and updates the badge
- [ ] 8.9 API integration tests (`pytest` + FastAPI `TestClient`) for scan, batch, feedback, logs, analytics and invalid input.
- **Gate 8 → wait for approval.**

### PHASE 9 — Documentation and cleanup
- [ ] 9.1 Add a "SUPERSEDED — see PROJECT_AUDIT_REPORT.md" banner to the top of `audit-reports/01`–`09`. Do not delete them.
- [ ] 9.2 Update `README.md`: honest architecture, the real dataset, real results (linked to `RESULTS.md`), exact commands for setup / prepare data / extract embeddings / train / evaluate / distill / run backend / run frontend / load extension, and known limitations. Keep the citation.
- [ ] 9.3 Update `PROJECT_OVERVIEW.md` to match.
- [ ] 9.4 Make sure no claim anywhere in the repo (README, dashboard, extension, metadata) presents paper numbers as our numbers. Grep for `95.41`, `98.55`, `94.88`, `93.10` and `1.44` and verify each occurrence is labelled as the paper's.
- [ ] 9.5 Remove dead code (placeholder NumPy models, unused fallbacks). Make sure `.gitignore` covers large artifacts. Write `artifacts/README.md` explaining how to regenerate each artifact.
- **Gate 9 → wait for approval.**

### PHASE 10 — Final verification and re-audit
- [ ] 10.1 Clean-run check from a fresh virtual environment: install, run the full test suite, and paste the summary (all must pass).
- [ ] 10.2 Re-run evaluation from the saved checkpoints and confirm the numbers match `RESULTS.md`.
- [ ] 10.3 Re-audit against the abstract: update `audit-reports/PROJECT_AUDIT_REPORT.md` with a new compliance matrix (COMPLETE / PARTIAL / MISSING) for every row, with code evidence.

  **Target:** every abstract row COMPLETE, except rows I explicitly accepted as documented deviations (e.g. dataset size, distilled transformers). List each accepted deviation.
- [ ] 10.4 Prepare a viva demo script, `DEMO_SCRIPT.md`: the 5–7 URLs to show (taken from the test set plus safe examples), the expected verdicts, and talking points for the base-paper reproduction and each enhancement.
- [ ] 10.5 Final summary for me:
  - abstract compliance X/Y
  - base-paper reproduction status
  - status of each of the four enhancements
  - our metrics vs the paper's
  - latency and size table
  - remaining limitations
  - confirmation that **every** checkbox in `TASK_CHECKLIST.md` is ticked with evidence
- **Final gate:** ask **"All checklist items are verified. Approve marking the project as FINISHED?"** Only after my "yes", add `**PROJECT STATUS: FINISHED — approved on <date>**` to the top of `TASK_CHECKLIST.md`.

---

## DEFINITION OF DONE

The project is finished only when **all** of these are true:

- [ ] The backend and frontend start without errors on Python 3.10+.
- [ ] All six embeddings (Word2Vec, FastText, GloVe, BERT, RoBERTa, GPT-2) are real models, and XLM-R is integrated for IDN URLs.
- [ ] The fusion attention + 1D CNN teacher is genuinely trained, and its checkpoint is a real file.
- [ ] Metrics come from a held-out test split with zero leakage, and are documented honestly against the paper.
- [ ] The distilled student exists as a real FP32 and INT8 ONNX model, with measured size and latency.
- [ ] Short-URL expansion is implemented safely (SSRF-protected, HEAD-only, hop- and time-limited).
- [ ] The homoglyph/IDN and free-host guards are tested and connected through one documented decision function.
- [ ] The dashboard, extension and MongoDB logging work end-to-end with the real model, and contain no fake data.
- [ ] All tests pass, and the documentation and re-audit are updated.
- [ ] I have approved every phase gate and the final gate.

**Start now with the step before Phase 0: read the required files, create `TASK_CHECKLIST.md`, and show it to me for approval before any code changes.**
