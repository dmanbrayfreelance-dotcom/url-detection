"""
Contextual Transformer Feature Extractor & Benchmark Pipeline.

Uses three frozen Hugging Face models (Option 1 - Distilled for CPU feasibility):
  - distilbert-base-uncased  (768 -> 43 PCA dims)
  - distilroberta-base       (768 -> 43 PCA dims)
  - distilgpt2               (768 -> 42 PCA dims)
Total contextual embedding dimension = 43 + 43 + 42 = 128 dims.

Methodology:
  1. Preprocesses each URL using URLSanitizer (stopwords removed, max 128 tokens).
  2. Tokenizes with `is_split_into_words=True, truncation=True, max_length=64` (dynamic padding).
  3. Extracts frozen last_hidden_state under `torch.no_grad()`.
  4. Aligns subword hidden states back to URL tokens by averaging over `word_ids`.
  5. Fits exact covariance PCA strictly on the training split (zero val/test leakage),
     saves PCA parameters to `ml_pipeline/artifacts/embeddings/transformer_pca.npz`,
     and writes float16 memmap caches `[N, 128, 128]` for train/val/test to
     `ml_pipeline/artifacts/cache/trans_{split}.npy`.
"""
import argparse
import csv
import ctypes
import gc
import json
import time
from ctypes import wintypes
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import torch
from transformers import AutoModel, AutoTokenizer

from ..config import ARTIFACTS_DIR, DATA_DIR, DEFAULT_MODEL_CONFIG
from ..preprocessing.url_sanitizer import URLSanitizer

CACHE_DIR = ARTIFACTS_DIR / "cache"
EMBEDDINGS_DIR = ARTIFACTS_DIR / "embeddings"
PROCESSED_DIR = DATA_DIR / "processed"
SEED = 42

MODEL_SPECS = [
    ("distilbert", "distilbert-base-uncased", 43, 0, 43, False),
    ("distilroberta", "distilroberta-base", 43, 43, 86, True),
    ("distilgpt2", "distilgpt2", 42, 86, 128, True),
]


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def get_ram_mb() -> Tuple[float, float]:
    """Returns (current_rss_mb, peak_rss_mb) on Windows via Win32 K32GetProcessMemoryInfo."""
    try:
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.K32GetProcessMemoryInfo.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
            wintypes.DWORD,
        ]
        k32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
        pmc = PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        handle = k32.GetCurrentProcess()
        if k32.K32GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb):
            return (
                round(pmc.WorkingSetSize / (1024 * 1024), 1),
                round(pmc.PeakWorkingSetSize / (1024 * 1024), 1),
            )
    except Exception:
        pass
    return (0.0, 0.0)


def load_split_tokens(split_name: str, limit: int = 0) -> Tuple[List[List[str]], np.ndarray]:
    csv_path = PROCESSED_DIR / f"{split_name}.csv"
    sanitizer = URLSanitizer(
        max_sequence_length=DEFAULT_MODEL_CONFIG.max_sequence_length,
        remove_stopwords=True,
    )
    token_lists: List[List[str]] = []
    labels: List[int] = []
    with open(csv_path, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            toks = sanitizer.get_token_strings(row["url"], include_delimiters=False, pad=False)
            if not toks:
                toks = ["<UNK>"]
            token_lists.append(toks[: DEFAULT_MODEL_CONFIG.max_sequence_length])
            labels.append(int(row["label"]))
            if limit > 0 and len(token_lists) >= limit:
                break
    return token_lists, np.array(labels, dtype=np.int64)


def load_hf_encoder(model_name: str, add_prefix_space: bool):
    tok_kwargs = {"use_fast": True}
    if add_prefix_space:
        tok_kwargs["add_prefix_space"] = True
    tokenizer = AutoTokenizer.from_pretrained(model_name, **tok_kwargs)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    model = AutoModel.from_pretrained(model_name)
    if hasattr(model.config, "use_cache"):
        model.config.use_cache = False
    model.eval()
    for p in model.parameters():
        p.requires_grad = False
    return tokenizer, model


def extract_batch_aligned_tokens(
    batch_tokens: List[List[str]],
    tokenizer,
    model,
    max_subword_len: int = 64,
) -> List[np.ndarray]:
    """
    Runs HF encoder on a batch of pre-split URL token lists and aligns subword
    last_hidden_state vectors back to original URL tokens via mean pooling over word_ids.
    Returns list of [num_tokens_kept, hidden_dim] float16 arrays (one per URL).
    """
    enc = tokenizer(
        batch_tokens,
        is_split_into_words=True,
        truncation=True,
        max_length=max_subword_len,
        padding=True,
        return_tensors="pt",
    )
    with torch.no_grad():
        out = model(**enc)
        hidden = out.last_hidden_state.cpu().numpy()  # [B, S_sub, H]

    hidden_dim = hidden.shape[-1]
    per_url: List[np.ndarray] = []
    for b_idx, toks in enumerate(batch_tokens):
        n_toks = min(len(toks), DEFAULT_MODEL_CONFIG.max_sequence_length)
        word_ids = enc.word_ids(batch_index=b_idx)
        sums = np.zeros((n_toks, hidden_dim), dtype=np.float32)
        counts = np.zeros((n_toks, 1), dtype=np.float32)
        for sub_idx, w_id in enumerate(word_ids):
            if w_id is not None and 0 <= w_id < n_toks:
                sums[w_id] += hidden[b_idx, sub_idx]
                counts[w_id, 0] += 1.0
        valid = counts[:, 0] > 0
        sums[valid] /= counts[valid]
        per_url.append(sums.astype(np.float16))
    return per_url


def run_benchmark(n_urls: int = 200, batch_size: int = 64, max_subword_len: int = 64) -> Dict:
    print(f"=== CPU Benchmark: {n_urls} URLs (batch_size={batch_size}, max_subwords={max_subword_len}) ===")
    torch.manual_seed(SEED)
    token_lists, _ = load_split_tokens("train", limit=n_urls)
    rss0, peak0 = get_ram_mb()
    print(f"Initial RAM: current={rss0} MB, peak={peak0} MB")

    results = {}
    total_infer_sec = 0.0
    total_load_sec = 0.0

    for key, hf_name, out_dim, _, _, add_prefix in MODEL_SPECS:
        t_load0 = time.perf_counter()
        tokenizer, model = load_hf_encoder(hf_name, add_prefix)
        t_load = time.perf_counter() - t_load0
        total_load_sec += t_load

        t_inf0 = time.perf_counter()
        n_tok_vectors = 0
        for start in range(0, len(token_lists), batch_size):
            batch = token_lists[start : start + batch_size]
            aligned = extract_batch_aligned_tokens(batch, tokenizer, model, max_subword_len)
            n_tok_vectors += sum(a.shape[0] for a in aligned)
        t_inf = time.perf_counter() - t_inf0
        total_infer_sec += t_inf

        rss, peak = get_ram_mb()
        est_30k_min = (t_inf / n_urls) * 30000.0 / 60.0
        results[key] = {
            "hf_model": hf_name,
            "load_sec": round(t_load, 2),
            "infer_200_sec": round(t_inf, 2),
            "urls_per_sec": round(n_urls / max(t_inf, 1e-6), 2),
            "est_30k_minutes": round(est_30k_min, 2),
            "ram_current_mb": rss,
            "ram_peak_mb": peak,
            "tokens_aligned": n_tok_vectors,
        }
        print(
            f"  [{key}] load={t_load:.2f}s | infer({n_urls})={t_inf:.2f}s "
            f"({n_urls/t_inf:.1f} urls/s) | est 30k={est_30k_min:.1f} min | RAM={rss} MB (peak {peak} MB)"
        )
        del model, tokenizer
        gc.collect()

    est_total_30k_min = (total_infer_sec / n_urls) * 30000.0 / 60.0 + total_load_sec / 60.0
    rss_end, peak_end = get_ram_mb()
    summary = {
        "n_urls_benchmarked": n_urls,
        "batch_size": batch_size,
        "max_subword_len": max_subword_len,
        "total_load_sec": round(total_load_sec, 2),
        "total_infer_200_sec": round(total_infer_sec, 2),
        "estimated_30k_total_minutes": round(est_total_30k_min, 2),
        "peak_ram_mb": peak_end,
        "per_model": results,
    }
    print(f"\nBenchmark Summary -> 200 URLs infer={total_infer_sec:.2f}s | Est. 30,000 URLs total={est_total_30k_min:.2f} min | Peak RAM={peak_end} MB")
    return summary


def fit_covariance_pca(vectors_f16: np.ndarray, n_components: int) -> Tuple[np.ndarray, np.ndarray]:
    """Fits exact PCA on [N_tokens, 768] training vectors in float64 via covariance eigendecomposition."""
    X = vectors_f16.astype(np.float64)
    mean = X.mean(axis=0)
    Xc = X - mean
    cov = (Xc.T @ Xc) / max(1, len(Xc) - 1)
    eigvals, eigvecs = np.linalg.eigh(cov)
    idx = np.argsort(eigvals)[::-1][:n_components]
    comps = eigvecs[:, idx].astype(np.float32)
    explained_var = float(eigvals[idx].sum() / max(eigvals.sum(), 1e-12))
    print(f"    PCA 768 -> {n_components}: explained variance = {explained_var*100:.2f}% (fitted on {len(Xc):,} train tokens)")
    return mean.astype(np.float32), comps


def run_full_extraction(batch_size: int = 64, max_subword_len: int = 64, chunk_ckpt: int = 2000) -> Dict:
    torch.manual_seed(SEED)
    np.random.seed(SEED)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    EMBEDDINGS_DIR.mkdir(parents=True, exist_ok=True)

    splits = {}
    for s in ("train", "val", "test"):
        toks, lbls = load_split_tokens(s)
        splits[s] = (toks, lbls)
        np.save(CACHE_DIR / f"labels_{s}.npy", lbls)

    # Create / open final output float16 memmaps [N, 128, 128]
    out_memmaps = {}
    for s, (toks, _) in splits.items():
        mmap_path = CACHE_DIR / f"trans_{s}.npy"
        if mmap_path.exists():
            mm = np.lib.format.open_memmap(mmap_path, mode="r+")
        else:
            mm = np.lib.format.open_memmap(
                mmap_path,
                mode="w+",
                dtype=np.float16,
                shape=(len(toks), DEFAULT_MODEL_CONFIG.max_sequence_length, DEFAULT_MODEL_CONFIG.transformer_dim),
            )
            mm[:] = 0
        out_memmaps[s] = mm

    ckpt_path = CACHE_DIR / "transformer_extract_ckpt.json"
    ckpt = json.loads(ckpt_path.read_text(encoding="utf-8")) if ckpt_path.exists() else {"completed_models": []}
    pca_path = EMBEDDINGS_DIR / "transformer_pca.npz"
    pca_dict = dict(np.load(pca_path)) if pca_path.exists() else {}

    t_all0 = time.perf_counter()
    for key, hf_name, out_dim, col_start, col_end, add_prefix in MODEL_SPECS:
        if key in ckpt["completed_models"]:
            print(f"[{key}] Already completed in checkpoint; skipping.")
            continue

        print(f"\n=== Extracting {key} ({hf_name}) -> dims [{col_start}:{col_end}] ===")
        t0 = time.perf_counter()
        tokenizer, model = load_hf_encoder(hf_name, add_prefix)

        # Pass through all splits once per model, keeping compact token vectors per split
        raw_split_vecs: Dict[str, List[np.ndarray]] = {}
        for s in ("train", "val", "test"):
            toks, _ = splits[s]
            per_url_vecs: List[np.ndarray] = []
            for start in range(0, len(toks), batch_size):
                batch = toks[start : start + batch_size]
                per_url_vecs.extend(extract_batch_aligned_tokens(batch, tokenizer, model, max_subword_len))
                if (start + batch_size) % chunk_ckpt < batch_size:
                    rss, peak = get_ram_mb()
                    print(f"  [{key}/{s}] {min(start + batch_size, len(toks)):,}/{len(toks):,} URLs | RAM={rss} MB (peak {peak} MB)")
            raw_split_vecs[s] = per_url_vecs

        del model, tokenizer
        gc.collect()

        # Fit PCA strictly on training split non-pad token vectors
        train_flat = np.concatenate(raw_split_vecs["train"], axis=0)
        mean_vec, comps = fit_covariance_pca(train_flat, out_dim)
        pca_dict[f"{key}_mean"] = mean_vec
        pca_dict[f"{key}_components"] = comps
        np.savez_compressed(pca_path, **pca_dict)
        del train_flat

        # Project all splits and write directly into float16 memmaps
        for s in ("train", "val", "test"):
            mm = out_memmaps[s]
            for i, u_vec in enumerate(raw_split_vecs[s]):
                proj = ((u_vec.astype(np.float32) - mean_vec) @ comps).astype(np.float16)
                n_t = min(proj.shape[0], DEFAULT_MODEL_CONFIG.max_sequence_length)
                mm[i, :n_t, col_start:col_end] = proj[:n_t]
            mm.flush()

        del raw_split_vecs
        gc.collect()

        ckpt["completed_models"].append(key)
        ckpt_path.write_text(json.dumps(ckpt, indent=2), encoding="utf-8")
        print(f"  [{key}] Finished in {time.perf_counter()-t0:.2f}s")

    file_sizes = {
        f"trans_{s}.npy": (CACHE_DIR / f"trans_{s}.npy").stat().st_size
        for s in ("train", "val", "test")
    }
    rss_end, peak_end = get_ram_mb()
    report = {
        "total_time_sec": round(time.perf_counter() - t_all0, 2),
        "peak_ram_mb": peak_end,
        "pca_artifact": str(pca_path),
        "cache_file_sizes_bytes": file_sizes,
    }
    print("\n=== Transformer Extraction Complete ===")
    print(json.dumps(report, indent=2))
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark and extract contextual transformer embeddings.")
    parser.add_argument("--benchmark", type=int, default=0, help="Run CPU benchmark on N URLs (e.g. 200) without full extraction.")
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--max-subwords", type=int, default=64)
    args = parser.parse_args()

    if args.benchmark > 0:
        run_benchmark(n_urls=args.benchmark, batch_size=args.batch_size, max_subword_len=args.max_subwords)
    else:
        run_full_extraction(batch_size=args.batch_size, max_subword_len=args.max_subwords)


if __name__ == "__main__":
    main()
