# TrackPhish Enhanced — ML Artifacts Guide

This directory holds generated vocabularies, trained static embeddings, cached transformer projections, trained PyTorch teacher/student checkpoints, exported ONNX models, and evaluation reports.

> **Git Tracking Policy:** Lightweight JSON reports, plots, `vocab.json`, and `model_metadata.json` are tracked/retained for auditability, whereas large binary weights, raw caches, and trained embedding matrices (`*.pt`, `*.onnx`, `*.npy`, `*.npz`, `*.model*`, `cache/`) are excluded via [`.gitignore`](../../.gitignore).

---

## Directory Layout & Regeneration Commands

Run all commands from the repository root (`trackphish-enhanced/`) inside the active virtual environment with both [`requirements.txt`](../../requirements.txt) and [`requirements-train.txt`](../../requirements-train.txt) installed, after preparing `data/processed/{train,val,test}.csv` via:

```bash
python -m ml_pipeline.data.prepare_dataset --target-total 30000 --seed 42
```

### 1. Vocabulary (`vocab.json`)
- **Path:** `ml_pipeline/artifacts/vocab.json`
- **Generated From:** `data/processed/train.csv` only (`max_vocab=20000`, `min_freq=2`).
- **Regenerate:**
  ```bash
  python -m ml_pipeline.preprocessing.build_vocab
  ```

### 2. Static Word Embeddings (`embeddings/`)
- **Files:**
  - `embeddings/word2vec.model` (`100d` Word2Vec)
  - `embeddings/fasttext.model` + `embeddings/fasttext.model.wv.vectors_ngrams.npy` (`100d` FastText, subword n-grams `3..6`)
  - `embeddings/glove_100d.npz` (`100d` log-bilinear GloVe)
- **Regenerate:**
  ```bash
  python -m ml_pipeline.embeddings.train_static
  ```

### 3. Contextual Transformer Projections & Split Caches (`embeddings/`, `cache/`)
- **Files:**
  - `embeddings/transformer_pca.npz` (`bert-base-uncased`, `roberta-base`, `gpt2` -> `43/43/42` = `128d` Paper track) & `embeddings/transformer_pca_enhanced.npz` (`+ xlm-roberta-base` `44d` -> `176d` Enhanced track)
  - `cache/trans_{train,val,test,external_benchmark}.npy` & `cache/trans_enh_*.npy` (`float16` contextual sequence memmaps)
  - `cache/labels_*.npy`, `cache/paper_teacher_logits_*.npy`, `cache/teacher_logits_*.npy`, `cache/extraction_manifest.json`
- **Regenerate:**
  - **Recommended (GPU):** Open and run [`colab_extract_transformers.ipynb`](../../colab_extract_transformers.ipynb), then extract `trackphish_colab_artifacts.zip` into `ml_pipeline/artifacts/`.
  - **Local HF Live Weights Cache:** Pre-download `bert-base-uncased`, `roberta-base`, `gpt2`, `xlm-roberta-base` via HuggingFace Hub, or set `HF_HUB_OFFLINE=1` once cached.

### 4. Auxiliary Feature Caches & Teacher Checkpoints (`cache/`, `checkpoints/`)
- **Files:**
  - `cache/aux_{train,val,test}.npy` (`[N, 6]` risk guard feature arrays computed automatically during training)
  - `checkpoints/trackphish_teacher_paper.pt` (`aux_dim=0`, paper variant)
  - `checkpoints/trackphish_teacher_enhanced.pt` (`aux_dim=6`, enhanced variant, `500,619` params)
  - `reports/training_history.json`, `reports/training_curves.png`
- **Regenerate:**
  ```bash
  python -m ml_pipeline.training.train --epochs 10 --batch-size 64 --patience 3
  ```

### 5. Held-Out Evaluation Reports & Metadata (`reports/`, `checkpoints/model_metadata.json`)
- **Regenerate Standalone V2 INT8 (Deployed Edge & Backend Default):**
  ```bash
  python -m ml_pipeline.training.distill_standalone_v2 --epochs 15 --batch-size 64
  ```
  Exports `checkpoints/standalone_student_v2.pt`, `onnx/standalone_student_v2_fp32.onnx`, `onnx/standalone_student_v2_int8.onnx` (`42,469 B`, SHA-256 `16387C0E96407DB2AA41AF7A225700AB21F7256B6AA429F1B64666DD40AEF5DF`), synced to `chrome_extension/models/standalone_student_v2_int8.onnx`.
  - `reports/confusion_matrix.png`, `reports/roc_curve.png`
  - `checkpoints/model_metadata.json`
- **Regenerate:**
  ```bash
  python -m ml_pipeline.training.evaluate --batch-size 64
  ```

### 6. Distilled Student & Quantized ONNX Models (`checkpoints/`, `onnx/`, `reports/`)
- **Files:**
  - `checkpoints/trackphish_student.pt` (`88,583` params PyTorch student, `0.3413 MB`)
  - `onnx/trackphish_student.onnx` (FP32 ONNX graph, `0.3396 MB`, `2.401 ms` model-only avg)
  - `onnx/trackphish_student_int8.onnx` (`QUInt8` dynamically quantized ONNX graph required by backend `onnx_student` mode, `0.0902 MB`, `4.005 ms` model-only avg)
  - `reports/distillation_benchmark.json`, `reports/e2e_latency_probe.json`
- **Regenerate:**
  ```bash
  python -m ml_pipeline.training.distill --epochs 12 --batch-size 64
  ```

---

## 7. Artifact Distribution & Fresh-Clone Restoration Strategy

Git keeps tracked files lean (`~3.73 MB`, `138` files) by excluding large checkpoints, ONNX binaries, embeddings, processed CSV splits, multi-GB memmap caches, and the `14.16 MB` Chrome extension WASM runtime via [`.gitignore`](../../.gitignore).

| Component | Local Files Outside Git | Size | Option A (Bundle Restore) | Option B (Fresh Regeneration) |
|---|---|---|---|---|
| **Datasets** | `data/processed/{train,val,test,ext_dev_*,*external_benchmark}.csv` | `1.77 MB` | Extract archive & verify | `python -m ml_pipeline.data.prepare_dataset --target-total 30000 --seed 42` |
| **Embeddings** | `ml_pipeline/artifacts/embeddings/{word2vec,fasttext,glove*,transformer_pca*}` | `49.38 MB` | Extract archive & verify | `python -m ml_pipeline.embeddings.train_static` (+ Colab PCA) |
| **Transformer Caches** | `ml_pipeline/artifacts/cache/{trans_*,static_*,aux_*,*logits*}.npy` | `~7.7 GB` | Extract Colab zip / rerun | Run [`colab_extract_transformers.ipynb`](../../colab_extract_transformers.ipynb) |
| **Checkpoints** | `ml_pipeline/artifacts/checkpoints/*.pt` | `4.79 MB` | Extract archive & verify | `python -m ml_pipeline.training.train --epochs 10 --batch-size 64` |
| **ONNX Models** | `ml_pipeline/artifacts/onnx/*.onnx` (`V1`, `V2`, Feature Student) | `0.83 MB` | Extract archive & verify | `python -m ml_pipeline.training.distill_standalone_v2 --epochs 15 --batch-size 64` |
| **Chrome Extension Assets** | `chrome_extension/models/*.onnx` + `chrome_extension/vendor/ort*` | `14.32 MB` | Extract archive & verify | Copy `standalone_student_v2_int8.onnx` to `chrome_extension/models/` + install `onnxruntime-web` WASM files into `chrome_extension/vendor/` |

* **Distributable Release Bundle (`56.02 MB` / `58,739,519` B, SHA-256 `21beb58c9d1d5ad0c561176d4685129d46003d114815fca215ae5c051ffdd78a`):**
  ```bash
  python -m ml_pipeline.artifacts.manage_artifacts --pack trackphish_runtime_artifacts_v2.zip
  ```
* **Verify Restored Bundle Checksums (`33/33` files against `artifact_checksums.json`):**
  ```bash
  python -m ml_pipeline.artifacts.manage_artifacts --verify
  ```
* **Optional Teacher-Mode Pretrained HF Dependencies (`~2.17 GB`):** `onnx_student` (V2 INT8) and `chrome_extension/` work 100% offline from `trackphish_runtime_artifacts_v2.zip`; live `teacher_attention` scans on new URLs additionally download `bert-base-uncased`, `roberta-base`, `gpt2`, and `xlm-roberta-base` into the HuggingFace cache once (then set `HF_HUB_OFFLINE=1`).
