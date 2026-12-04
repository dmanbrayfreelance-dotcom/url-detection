"""
Phase 3 Real Embedding Tests.
Verifies:
  - Real Word2Vec, FastText, GloVe models load without hash placeholders
  - Real DistilBERT, DistilRoBERTa, DistilGPT-2 + training-only PCA load cleanly
  - Cached train/val/test transformer arrays exist with exact shapes and zero NaNs
  - Live contextual extraction matches Colab GPU cache
  - Final combined per-URL tensor shape is [128, 428] (100 + 100 + 100 + 128)
"""
import csv
import gc
from pathlib import Path
import numpy as np
import pytest

from ml_pipeline.embeddings.static_embeddings import StaticEmbeddingExtractor
from ml_pipeline.embeddings.transformer_embeddings import ContextualTransformerExtractor
from ml_pipeline.preprocessing.url_sanitizer import URLSanitizer

TEST_CSV = Path(__file__).resolve().parent.parent / "data" / "processed" / "test.csv"


def test_no_hash_placeholders_and_fail_loudly(tmp_path):
    assert not hasattr(StaticEmbeddingExtractor, "_hash_token")
    assert not hasattr(ContextualTransformerExtractor, "_build_position_encoding")

    with pytest.raises(FileNotFoundError):
        StaticEmbeddingExtractor(embeddings_dir=tmp_path)

    with pytest.raises(FileNotFoundError):
        ContextualTransformerExtractor(embeddings_dir=tmp_path, cache_dir=tmp_path)


def test_cached_transformer_splits_shapes_and_finite():
    trans_ext = ContextualTransformerExtractor()
    expected = {"train": 24000, "val": 3000, "test": 3000}
    for split, n in expected.items():
        arr = trans_ext.load_split_cache(split)
        assert arr.shape == (n, 128, 128)
        assert arr.dtype == np.float16
        sample = np.asarray(arr[:200], dtype=np.float32)
        assert np.isfinite(sample).all()
        assert (np.abs(sample).sum(axis=(1, 2)) > 0).all()
        del sample, arr
        gc.collect()


def test_combined_428_dim_tensor_and_live_cache_parity():
    sanitizer = URLSanitizer(max_sequence_length=128, remove_stopwords=True)
    static_ext = StaticEmbeddingExtractor()
    trans_ext = ContextualTransformerExtractor(device="cpu")
    test_cache = trans_ext.load_split_cache("test")

    with open(TEST_CSV, "r", encoding="utf-8") as f:
        rows = [r for _, r in zip(range(5), csv.DictReader(f))]

    for idx, row in enumerate(rows):
        tokens = sanitizer.get_token_strings(row["url"], include_delimiters=False, pad=False)
        static_seq = static_ext.extract_static_sequence(tokens)
        trans_seq = trans_ext.extract_contextual_sequence(tokens)

        assert static_seq.shape == (128, 300)
        assert static_seq.dtype == np.float32
        assert trans_seq.shape == (128, 128)
        assert trans_seq.dtype == np.float32

        combined = np.concatenate([static_seq, trans_seq], axis=-1)
        assert combined.shape == (128, 428)
        assert np.isfinite(combined).all()

        # Verify zero padding beyond token count
        n_tok = min(len(tokens), 128)
        if n_tok < 128:
            assert np.allclose(combined[n_tok:], 0.0)

        # Verify live CPU extraction aligns closely with Colab GPU fp16 cache
        cached_row = np.asarray(test_cache[idx], dtype=np.float32)
        max_diff = float(np.max(np.abs(trans_seq[:n_tok] - cached_row[:n_tok])))
        assert max_diff < 0.15, f"Row {idx} live vs cache max_diff={max_diff}"
