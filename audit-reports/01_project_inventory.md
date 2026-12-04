> **SUPERSEDED — see PROJECT_AUDIT_REPORT.md**
>
> *Historical pre-remediation audit report (2026-11-29). Preserved for archive reference only; current measured results and remediation status are documented in [RESULTS.md](../RESULTS.md), [data/DATASET_CARD.md](../data/DATASET_CARD.md), and [TASK_CHECKLIST.md](../TASK_CHECKLIST.md).*

# AUDIT REPORT 01: PROJECT INVENTORY & SYSTEM ARTIFACT IDENTIFICATION

**Audit Date:** 2026-11-29  
**Auditor:** Senior Software Architect, IEEE Research Reviewer & ML QA Auditor  
**Project:** TrackPhish Enhanced (Phishing URL Detection System)  
**Reference Paper:** IEEE Transactions on Information Forensics and Security (TIFS) Vol. 20, 2025: *"TrackPhish: A Multi-Embedding Attention-Enhanced 1D CNN Model for Phishing URL Detection"*  

---

## 1. Executive Summary & Audit Scope
This report documents the comprehensive physical and logical discovery of all project components in the workspace `trackphish-enhanced` and its immediate parent directories. Every file, model checkpoint, training script, database interface, API endpoint, frontend view, and documentation item has been cataloged and verified through file system inspection and code analysis.

---

## 2. Document Discovery & Physical Location

| Artifact | Source File Location | File Size | Format | Status & Verification |
| :--- | :--- | :--- | :--- | :--- |
| **Approved Abstract** | `../TrackPhish_Phishing_URL_Detection_Abstract.pdf` | 264,792 bytes | PDF (5 pages) | **VERIFIED:** Extracted text completely. Covers problem statement, multi-embedding fusion attention 1D CNN, dataset split, reported metrics, and 4 major extensions. |
| **IEEE Base Paper** | `../TrackPhish_Phishing_URL_Detection_ ieee paper.pdf` | 1,490,352 bytes | PDF (11 pages) | **VERIFIED:** IEEE TIFS Vol. 20, 2025, pp. 12188–12198. Authors: C. Kondaiah, A. R. Pais, R. S. Rao. Contains 8 major result tables and 9 figures. |
| **Project Overview** | `PROJECT_OVERVIEW.md` | 10,744 bytes | Markdown | **VERIFIED:** Detailed execution manual, architectural diagram, benchmark comparisons, curl/powershell commands. |
| **System README** | `README.md` | 18,828 bytes | Markdown | **VERIFIED:** Comprehensive system design, cloud URLs, MongoDB schema, architecture diagrams. |

---

## 3. Technology Stack & Environment Dependencies

| Layer | Component | Technologies Identified | Evidence & Configuration |
| :--- | :--- | :--- | :--- |
| **Runtime** | Python Core | Python 3.10+ (Tested on Python 3.14 on Windows) | `requirements.txt`, `backend/Dockerfile` |
| **Frontend** | Single Page App | React 18.2, Vite, Tailwind CSS, Lucide React icons | `frontend/package.json`, `frontend/vite.config.js` |
| **Backend API** | REST Server | FastAPI 0.109+, Uvicorn 0.27+, Pydantic v2 | `backend/main.py`, `backend/schemas/url_scan.py` |
| **ML/DL Pipeline** | Neural Network | PyTorch (with pure vectorized NumPy fallback), Scikit-Learn | `ml_pipeline/models/trackphish_1dcnn.py` |
| **Edge Inference** | Distilled ONNX | ONNX Runtime (with NumPy vectorized student fallback) | `ml_pipeline/models/student_distiller.py` |
| **Security Guards** | Specialized Regex / Unicode | `unicodedata`, IDNA, Shannon Entropy, Punycode decoder | `ml_pipeline/preprocessing/` |
| **Database** | Persistence | MongoDB Atlas (`pymongo`), In-Memory buffer fallback | `backend/core/db.py` |
| **Browser Ext** | Client Plugin | Google Chrome Extension Manifest V3 | `chrome_extension/manifest.json` |
| **Deployment** | Cloud PaaS | Render (Backend API), Vercel (Frontend Web App) | `render.yaml`, `vercel.json` |

---

## 4. Codebase Directory Inventory

### 4.1 Machine Learning Pipeline (`ml_pipeline/`)
- `ml_pipeline/config.py`: Central hyperparameters (max seq len 128, embedding dims 100+100+100+128=428, 128 CNN filters, brand dictionaries, free host list).
- `ml_pipeline/preprocessing/url_sanitizer.py`: Delimiter-aware regex tokenizer (`/`, `.`, `-`, `_`, `?`, `=`, `&`, `@`, `%`), extracts tokens, character offsets, and URL components without network calls.
- `ml_pipeline/preprocessing/homoglyph_guard.py`: Punycode (`xn--`) decoder, Unicode script analyzer, confusable lookalike character normalizer (Cyrillic, Greek, fullwidth Latin).
- `ml_pipeline/preprocessing/free_host_analyzer.py`: Identifies hosting platforms (Google Sites, Wix, WordPress, GitHub Pages, Netlify) and shorteners (bit.ly, tinyurl); extracts user-controlled path slugs.
- `ml_pipeline/preprocessing/lexical_entropy.py`: Calculates Shannon entropy across URL/host/path/query, flags IP hostnames, detects base64 blobs and brand spoofing.
- `ml_pipeline/embeddings/static_embeddings.py`: Generates Word2Vec, FastText (character n-grams 3-6), and GloVe co-occurrence representations (100d each).
- `ml_pipeline/embeddings/transformer_embeddings.py`: Generates contextual embeddings (128d) simulating BERT/RoBERTa/XLM-RoBERTa positional and token representations.
- `ml_pipeline/models/fusion_attention.py`: Implements Scaled Dot-Product Fusion Attention $\text{Attention}(Q,K,V)=\text{Softmax}(QK^T/\sqrt{d_k})V$.
- `ml_pipeline/models/trackphish_1dcnn.py`: Implements Dual Conv1D (128 filters, kernel 3) $\to$ GlobalMaxPooling1D $\to$ Dense(256) $\to$ Dropout(0.2) $\to$ Dense(128) $\to$ Sigmoid.
- `ml_pipeline/models/student_distiller.py`: Distillation pipeline using $T^2 \cdot \text{KL}(p_T \parallel p_S) + (1-\alpha) \cdot \text{BCE}$.
- `ml_pipeline/training/train.py`: CLI training runner for teacher and student models.
- `ml_pipeline/training/evaluate.py`: Computes Accuracy, Precision, Recall, F-measure, False Positive Rate (FPR), ROC-AUC, and latency benchmarks.
- `ml_pipeline/training/explainability.py`: Generates normalized token attention heat weights and human-readable plain English / forensic rationales.

### 4.2 Backend Server (`backend/`)
- `backend/main.py`: FastAPI server configuration with CORS middleware, health check, router mounting, and lifespan database handlers.
- `backend/core/config.py`: Environment configuration loader (`.env` parser, CORS origins, MongoDB URI).
- `backend/core/db.py`: Dual-mode MongoDB Atlas driver with an automatic in-memory buffer fallback when Atlas network/DNS is blocked.
- `backend/schemas/url_scan.py`: Pydantic models for single scan requests, responses, batch uploads, feedback, and audit queries.
- `backend/services/inference_service.py`: Orchestrates URL sanitation, guards, embedding extraction, teacher/student inference, and database logging.
- `backend/services/batch_service.py`: Bulk scanner processing up to 500 URLs per run, calculating aggregated metrics and generating downloadable CSV reports.
- `backend/services/feedback_service.py`: Human-in-the-loop analyst feedback submission and correction pipeline.
- `backend/routers/`: Modular FastAPI routers for `/scan`, `/batch`, `/analytics`, `/logs`, and `/feedback`.

### 4.3 Frontend Web Application (`frontend/`)
- `frontend/src/App.jsx`: Responsive layout container with persistent sidebar navigation (Dashboard, URL Scanner, Batch Threats, Audit Logs).
- `frontend/src/components/UrlScannerCard.jsx`: Interactive URL inspection input with preset test cases (Legitimate, Homoglyph, Free Host, IP Host, Shortener).
- `frontend/src/components/TokenHeatmapView.jsx`: Visual token attention heat-map rendering tokens color-coded by attention weight (Low, Moderate, High, Critical).
- `frontend/src/components/RiskBreakdownCard.jsx`: Multi-guard radar metrics, Shannon entropy meters, and lexical breakdown cards.
- `frontend/src/components/PhishingReasonCard.jsx`: Dual plain English ("The Bait", "The Trick", "The Danger") and technical RFC forensic reasoning cards.
- `frontend/src/components/BatchScannerPanel.jsx`: CSV drag-and-drop batch threat analyzer with live progress bar and CSV report export.
- `frontend/src/components/FeedbackModal.jsx`: Modal dialog allowing security analysts to report false positives/negatives with analyst notes.
- `frontend/src/pages/DashboardPage.jsx`: Live operational overview with threat counters, gauge meters, and system health status.
- `frontend/src/pages/AuditLogsPage.jsx`: Filterable, searchable table of past URL scans retrieved from backend persistence.

### 4.4 Chrome Extension (`chrome_extension/`)
- `chrome_extension/manifest.json`: Manifest V3 configuration with activeTab, scripting, and storage permissions.
- `chrome_extension/background.js`: Service worker managing badge counters and alert states.
- `chrome_extension/content.js`: Passive in-page script detecting Punycode links and DOM links.
- `chrome_extension/popup.html` & `popup.js`: Client-side popup UI allowing immediate one-click zero-visit scanning of the active tab URL.

---

## 5. Artifacts and Datasets

- `data/samples/sample_urls.csv`: 32 curated real-world URLs covering benign corporate platforms, financial institutions, homoglyph lookalikes, free hosting phishing, and IP hosts.
- `ml_pipeline/artifacts/checkpoints/model_metadata.json`: Complete training record, hyperparameters, and live test performance metrics.
- `ml_pipeline/artifacts/checkpoints/trackphish_teacher.pt`: Serialized model weight descriptor.
- `ml_pipeline/artifacts/onnx/trackphish_student.onnx`: Serialized ONNX student model marker.

---

## 6. Audit Inventory Assessment
**Verdict:** All core source code modules, endpoints, user interfaces, preprocessing guards, and documentation described in the repository exist and are properly structured. Physical copies of both the Approved Abstract and IEEE Base Paper were located in the project's parent directory and successfully extracted.
