"""
Real Static Embeddings for TrackPhish: Word2Vec (100d), FastText (100d), and GloVe (100d).

Loads the trained artifacts from `ml_pipeline/artifacts/embeddings/`:
  - word2vec.model (Gensim Skip-Gram, 100d)
  - fasttext.model (Gensim FastText with char n-grams 3-6, 100d)
  - glove_100d.npz (Co-occurrence GloVe trained on training URLs, 100d)

Fails loudly with FileNotFoundError if trained artifacts are missing.
No hash-based or random placeholder fallbacks exist.
"""
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
from gensim.models import FastText, Word2Vec

from ..config import ARTIFACTS_DIR, DEFAULT_MODEL_CONFIG

try:
    import torch
    import torch.nn as nn
    HAS_TORCH = True
except ImportError:
    HAS_TORCH = False

EMBEDDINGS_DIR = ARTIFACTS_DIR / "embeddings"


class StaticEmbeddingExtractor:
    """
    Loads trained Word2Vec (100d), FastText (100d), and GloVe (100d) models
    and outputs [max_seq_len, 300] static feature matrices per URL.
    """

    def __init__(
        self,
        word2vec_dim: int = DEFAULT_MODEL_CONFIG.word2vec_dim,
        fasttext_dim: int = DEFAULT_MODEL_CONFIG.fasttext_dim,
        glove_dim: int = DEFAULT_MODEL_CONFIG.glove_dim,
        max_seq_len: int = DEFAULT_MODEL_CONFIG.max_sequence_length,
        embeddings_dir: Optional[Path] = None,
        mode: str = "paper",
    ):
        self.w2v_dim = word2vec_dim
        self.ft_dim = fasttext_dim
        self.glove_dim = glove_dim
        self.total_static_dim = word2vec_dim + fasttext_dim + glove_dim
        self.max_seq_len = max_seq_len
        self.mode = mode
        self.embeddings_dir = Path(embeddings_dir) if embeddings_dir else EMBEDDINGS_DIR

        suffix = "_enhanced" if mode == "enhanced" else ""
        w2v_path = self.embeddings_dir / f"word2vec{suffix}.model"
        ft_path = self.embeddings_dir / f"fasttext{suffix}.model"
        glove_path = self.embeddings_dir / f"glove{suffix}_100d.npz"

        for p in (w2v_path, ft_path, glove_path):
            if not p.exists():
                raise FileNotFoundError(
                    f"Missing trained static embedding artifact: {p}. "
                    f"Run `python -m ml_pipeline.embeddings.train_static` first."
                )

        self.w2v = Word2Vec.load(str(w2v_path))
        self.ft = FastText.load(str(ft_path))
        glove_data = np.load(glove_path, allow_pickle=True)
        tokens_arr = glove_data["tokens"]
        vecs_arr = glove_data["vectors"].astype(np.float32)
        self.glove_map: Dict[str, np.ndarray] = {
            str(tok): vecs_arr[idx] for idx, tok in enumerate(tokens_arr)
        }
        self._glove_unk = self.glove_map.get("<UNK>", np.zeros(self.glove_dim, dtype=np.float32))
        self._w2v_unk = (
            self.w2v.wv["<UNK>"].astype(np.float32)
            if "<UNK>" in self.w2v.wv
            else np.zeros(self.w2v_dim, dtype=np.float32)
        )

    def embed_token_word2vec(self, token: str) -> np.ndarray:
        """Looks up trained Word2Vec vector (or <UNK>/zero if OOV)."""
        if not token or token == "<PAD>":
            return np.zeros(self.w2v_dim, dtype=np.float32)
        tok = token.lower()
        if tok in self.w2v.wv:
            return self.w2v.wv[tok].astype(np.float32)
        return self._w2v_unk.copy()

    def embed_token_fasttext(self, token: str) -> np.ndarray:
        """Looks up trained FastText vector (synthesizes subword char n-grams for OOV)."""
        if not token or token == "<PAD>":
            return np.zeros(self.ft_dim, dtype=np.float32)
        tok = token.lower()
        return self.ft.wv[tok].astype(np.float32)

    def embed_token_glove(self, token: str) -> np.ndarray:
        """Looks up trained co-occurrence GloVe vector (or <UNK> if OOV)."""
        if not token or token == "<PAD>":
            return np.zeros(self.glove_dim, dtype=np.float32)
        tok = token.lower()
        return self.glove_map.get(tok, self._glove_unk).astype(np.float32)

    def extract_static_sequence(self, tokens: List[str]) -> np.ndarray:
        """
        Extracts concatenated static embeddings [Word2Vec(100), FastText(100), GloVe(100)].
        Returns shape [max_seq_len, 300] (float32).
        """
        seq_embedding = np.zeros((self.max_seq_len, self.total_static_dim), dtype=np.float32)
        for i, tok in enumerate(tokens[: self.max_seq_len]):
            if not tok or tok == "<PAD>":
                continue
            w2v = self.embed_token_word2vec(tok)
            ft = self.embed_token_fasttext(tok)
            glove = self.embed_token_glove(tok)
            seq_embedding[i] = np.concatenate([w2v, ft, glove], axis=0)
        return seq_embedding
