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
  - `embeddings/transformer_pca.npz` (training-only covariance PCA: `768 -> 43/43/42` = `128d` across `distilbert-base-uncased`, `distilroberta-base`, `distilgpt2`)
  - `cache/trans_{train,val,test}.npy` (`float16` contextual sequence memmaps `[N, 128, 128]`)
  - `cache/labels_{train,val,test}.npy`, `cache/extraction_manifest.json`, `cache/transformer_extract_ckpt.json`
- **Regenerate:**
  - **Recommended (GPU):** Open and run [`colab_extract_transformers.ipynb`](../../colab_extract_transformers.ipynb), then sync `transformer_pca.npz` into `ml_pipeline/artifacts/embeddings/` and `trans_*.npy`, `labels_*.npy`, and JSON manifests into `ml_pipeline/artifacts/cache/`.
  - **Local CPU Benchmark / Fallback:**
    ```bash
    python -m ml_pipeline.embeddings.extract_transformers --benchmark 200
    ```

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
- **Files:**
  - `reports/metrics.json` (TF-IDF LR baseline, Paper Teacher, Enhanced Teacher, Enhanced + Offline Guards, plus separated IEEE paper reported metrics)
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
