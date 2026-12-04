"""
Real Contextual Transformer Embeddings: DistilBERT, DistilRoBERTa, and DistilGPT-2.

Uses:
  - Frozen Hugging Face encoders (`distilbert-base-uncased`, `distilroberta-base`, `distilgpt2`)
  - Subword-to-URL-token mean pooling via `word_ids` (`max_length=64`)
  - Training-only covariance PCA projections (`768 -> 43 / 43 / 42` = `128 dims`)
    loaded from `ml_pipeline/artifacts/embeddings/transformer_pca.npz`
  - Pre-extracted split caches `ml_pipeline/artifacts/cache/trans_{train,val,test}.npy` (`float16`)

Fails loudly with FileNotFoundError if PCA or cache files are missing.
No hash-based or random placeholder fallbacks exist.
"""
from pathlib import Path
import gc
import os
from typing import Dict, List, Optional, Tuple

os.environ.setdefault("HF_DEACTIVATE_ASYNC_LOAD", "1")

import numpy as np
import torch
from transformers import AutoModel, AutoTokenizer

from ..config import ARTIFACTS_DIR, DEFAULT_MODEL_CONFIG, ENABLE_XLMR_FOR_IDN, SEED

EMBEDDINGS_DIR = ARTIFACTS_DIR / "embeddings"
CACHE_DIR = ARTIFACTS_DIR / "cache"

MODEL_SPECS: List[Tuple[str, str, int, int, int, bool]] = [
    ("bert", "bert-base-uncased", 43, 0, 43, False),
    ("roberta", "roberta-base", 43, 43, 86, True),
    ("gpt2", "gpt2", 42, 86, 128, True),
]
ENHANCED_MODEL_SPECS: List[Tuple[str, str, int, int, int, bool]] = [
    ("bert", "bert-base-uncased", 44, 0, 44, False),
    ("roberta", "roberta-base", 44, 44, 88, True),
    ("gpt2", "gpt2", 44, 88, 132, True),
    ("xlm_roberta", "xlm-roberta-base", 44, 132, 176, False),
]
XLMR_MODEL_NAME = "xlm-roberta-base"


def has_idn_or_non_ascii(tokens: List[str], raw_url: Optional[str] = None) -> bool:
    """Returns True if URL text or tokens contain non-ASCII Unicode or Punycode ('xn--') labels."""
    texts = list(tokens) + ([raw_url] if raw_url else [])
    for text in texts:
        if not text:
            continue
        if "xn--" in text.lower() or any(ord(ch) > 127 for ch in text):
            return True
    return False


def _build_orthonormal_projection(in_dim: int, out_dim: int, seed: int = SEED) -> np.ndarray:
    """Deterministic seeded orthonormal projection [in_dim, out_dim] for optional XLM-R features."""
    rng = np.random.default_rng(seed)
    if in_dim >= out_dim:
        mat = rng.standard_normal((in_dim, out_dim)).astype(np.float32)
        q, _ = np.linalg.qr(mat)
        return q[:, :out_dim].astype(np.float32)
    mat = rng.standard_normal((out_dim, in_dim)).astype(np.float32)
    q, _ = np.linalg.qr(mat)
    return q[:, :in_dim].T.astype(np.float32)


def _pool_subwords_to_words(
    clean_batch: List[List[str]],
    enc: object,
    hidden: np.ndarray,
    max_seq_len: int,
) -> np.ndarray:
    """Mean-pools subword hidden states back onto URL token boundaries using word_ids()."""
    batch_size = len(clean_batch)
    hdim = hidden.shape[-1]
    pooled = np.zeros((batch_size, max_seq_len, hdim), dtype=np.float32)
    for b_idx, toks in enumerate(clean_batch):
        n_toks = min(len(toks), max_seq_len)
        word_ids = enc.word_ids(batch_index=b_idx)
        sums = np.zeros((n_toks, hdim), dtype=np.float32)
        counts = np.zeros((n_toks, 1), dtype=np.float32)
        for sub_idx, w_id in enumerate(word_ids):
            if w_id is not None and 0 <= w_id < n_toks:
                sums[w_id] += hidden[b_idx, sub_idx]
                counts[w_id, 0] += 1.0
        valid = counts[:, 0] > 0
        sums[valid] /= counts[valid]
        pooled[b_idx, :n_toks] = sums
    return pooled


class ContextualTransformerExtractor:
    """
    Extracts 128-dimensional contextual token embeddings from frozen
    DistilBERT (43d) + DistilRoBERTa (43d) + DistilGPT-2 (42d) with training-only PCA,
    and loads pre-extracted split caches for fast training/evaluation.
    """

    def __init__(
        self,
        transformer_dim: Optional[int] = None,
        max_seq_len: int = DEFAULT_MODEL_CONFIG.max_sequence_length,
        max_subwords: int = 256,
        embeddings_dir: Optional[Path] = None,
        cache_dir: Optional[Path] = None,
        device: Optional[str] = None,
        keep_models_loaded: bool = False,
        enable_xlmr: Optional[bool] = None,
        xlmr_model_name: str = XLMR_MODEL_NAME,
        mode: str = "paper",
    ):
        self.mode = mode if mode in ("paper", "enhanced") else "paper"
        self.specs = MODEL_SPECS if self.mode == "paper" else ENHANCED_MODEL_SPECS
        self.transformer_dim = transformer_dim or (128 if self.mode == "paper" else 176)
        self.max_seq_len = max_seq_len
        self.max_subwords = max_subwords
        self.embeddings_dir = Path(embeddings_dir) if embeddings_dir else EMBEDDINGS_DIR
        self.cache_dir = Path(cache_dir) if cache_dir else CACHE_DIR
        self.device = torch.device(device if device else ("cuda" if torch.cuda.is_available() else "cpu"))
        self.keep_models_loaded = keep_models_loaded
        self.enable_xlmr = (False if self.mode == "enhanced" else (ENABLE_XLMR_FOR_IDN if enable_xlmr is None else enable_xlmr))
        self.xlmr_model_name = xlmr_model_name
        self._xlmr_projection: Optional[np.ndarray] = None

        pca_filename = "transformer_pca.npz" if self.mode == "paper" else "transformer_pca_enhanced.npz"
        self.pca_path = self.embeddings_dir / pca_filename
        if not self.pca_path.exists():
            raise FileNotFoundError(
                f"Missing PCA artifact: {self.pca_path}. "
                f"Run Colab extraction (`colab_extract_transformers.ipynb`) and sync `{pca_filename}`."
            )

        pca_data = np.load(self.pca_path)
        self.pca_params: Dict[str, Tuple[np.ndarray, np.ndarray]] = {}
        for key, _, out_dim, _, _, _ in self.specs:
            mean_k = f"{key}_mean"
            comp_k = f"{key}_components"
            if mean_k not in pca_data or comp_k not in pca_data:
                raise KeyError(f"Missing '{mean_k}' or '{comp_k}' in {self.pca_path}")
            mean_arr = pca_data[mean_k].astype(np.float32)
            comp_arr = pca_data[comp_k].astype(np.float32)
            if comp_arr.shape == (out_dim, 768):
                comp_arr = comp_arr.T
            assert mean_arr.shape == (768,) and comp_arr.shape == (768, out_dim)
            self.pca_params[key] = (mean_arr, comp_arr)

        # Lazy-loaded HF models for live single/batch URL inference
        self._encoders: Dict[str, Tuple[object, object]] = {}

    def _load_single_encoder(self, hf_name: str, add_prefix: bool) -> Tuple[object, object]:
        if not self.keep_models_loaded:
            gc.collect()
        tok_kwargs = {"use_fast": True}
        if add_prefix:
            tok_kwargs["add_prefix_space"] = True
        try:
            tokenizer = AutoTokenizer.from_pretrained(hf_name, local_files_only=True, **tok_kwargs)
            model = AutoModel.from_pretrained(
                hf_name, local_files_only=True, low_cpu_mem_usage=True, dtype=torch.float32
            )
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1455 or "1455" in str(exc):
                raise
            tokenizer = AutoTokenizer.from_pretrained(hf_name, **tok_kwargs)
            model = AutoModel.from_pretrained(
                hf_name, low_cpu_mem_usage=True, dtype=torch.float32
            )
        if tokenizer.pad_token is None:
            tokenizer.pad_token = tokenizer.eos_token
        if hasattr(model.config, "use_cache"):
            model.config.use_cache = False
        model.to(self.device)
        model.eval()
        for p in model.parameters():
            p.requires_grad = False
        return tokenizer, model

    def load_split_cache(self, split_name: str) -> np.ndarray:
        """Loads memory-mapped float16 transformer cache [N, 128, D] for a split."""
        prefix = "trans" if self.mode == "paper" else "trans_enh"
        cache_path = self.cache_dir / f"{prefix}_{split_name}.npy"
        if not cache_path.exists():
            raise FileNotFoundError(
                f"Missing cached transformer split: {cache_path}. "
                f"Sync `{prefix}_{split_name}.npy` from Colab into `{self.cache_dir}`."
            )
        return np.load(cache_path, mmap_mode="r")

    def _run_encoder_pooled(
        self,
        key: str,
        hf_name: str,
        add_prefix: bool,
        clean_batch: List[List[str]],
    ) -> np.ndarray:
        """Runs a single frozen encoder over clean_batch and returns word-aligned [B, max_seq_len, 768]."""
        if key in self._encoders:
            tokenizer, model = self._encoders[key]
        else:
            tokenizer, model = self._load_single_encoder(hf_name, add_prefix)
            if self.keep_models_loaded:
                self._encoders[key] = (tokenizer, model)

        enc = tokenizer(
            clean_batch,
            is_split_into_words=True,
            truncation=True,
            max_length=self.max_subwords,
            padding=True,
            return_tensors="pt",
        )
        inputs = {k: v.to(self.device) for k, v in enc.items()}
        with torch.no_grad():
            hidden = model(**inputs).last_hidden_state.cpu().numpy()

        pooled = _pool_subwords_to_words(clean_batch, enc, hidden, self.max_seq_len)
        del inputs, enc, hidden

        if not self.keep_models_loaded and key not in self._encoders:
            del model, tokenizer
            gc.collect()

        return pooled

    def extract_contextual_batch(
        self,
        batch_tokens: List[List[str]],
        raw_urls: Optional[List[Optional[str]]] = None,
    ) -> np.ndarray:
        """
        Extracts [B, max_seq_len, 128] float32 contextual embeddings live for a batch of token lists.
        When `enable_xlmr=True`, IDN/non-ASCII URLs additionally run through `xlm-roberta-base`.
        """
        clean_batch = [
            [t for t in toks[: self.max_seq_len] if t and t != "<PAD>"] or ["<UNK>"]
            for toks in batch_tokens
        ]
        out_arr = np.zeros((len(clean_batch), self.max_seq_len, self.transformer_dim), dtype=np.float32)

        specs = getattr(self, "specs", None)
        if specs is None:
            if hasattr(self, "pca_params") and "distilbert" in self.pca_params:
                specs = [
                    ("distilbert", "distilbert-base-uncased", 43, 0, 43, False),
                    ("distilroberta", "distilroberta-base", 43, 43, 86, True),
                    ("distilgpt2", "distilgpt2", 42, 86, 128, True),
                ]
            else:
                specs = MODEL_SPECS

        for key, hf_name, _, col_start, col_end, add_prefix in specs:
            mean_vec, comps = self.pca_params[key]
            pooled = self._run_encoder_pooled(key, hf_name, add_prefix, clean_batch)
            for b_idx, toks in enumerate(clean_batch):
                n_toks = min(len(toks), self.max_seq_len)
                proj = (pooled[b_idx, :n_toks] - mean_vec) @ comps
                out_arr[b_idx, :n_toks, col_start:col_end] = proj

        if self.enable_xlmr:
            idn_indices = [
                i for i, toks in enumerate(clean_batch)
                if has_idn_or_non_ascii(toks, raw_urls[i] if raw_urls and i < len(raw_urls) else None)
            ]
            if idn_indices:
                idn_batch = [clean_batch[i] for i in idn_indices]
                xlmr_pooled = self._run_encoder_pooled("xlmr", self.xlmr_model_name, False, idn_batch)
                in_dim = xlmr_pooled.shape[-1]
                if self._xlmr_projection is None or self._xlmr_projection.shape != (in_dim, self.transformer_dim):
                    self._xlmr_projection = _build_orthonormal_projection(in_dim, self.transformer_dim, SEED)
                for local_idx, orig_idx in enumerate(idn_indices):
                    n_toks = min(len(clean_batch[orig_idx]), self.max_seq_len)
                    xlmr_proj = xlmr_pooled[local_idx, :n_toks] @ self._xlmr_projection
                    out_arr[orig_idx, :n_toks] = 0.5 * out_arr[orig_idx, :n_toks] + 0.5 * xlmr_proj

        return out_arr

    def extract_contextual_sequence(
        self,
        tokens: List[str],
        raw_url: Optional[str] = None,
    ) -> np.ndarray:
        """Extracts [max_seq_len, 128] float32 contextual embeddings for one URL."""
        raw_urls = [raw_url] if raw_url is not None else None
        return self.extract_contextual_batch([tokens], raw_urls=raw_urls)[0]
