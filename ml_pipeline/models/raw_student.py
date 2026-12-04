"""
Independent Raw-URL Knowledge-Distilled Student Model (Phase 4 & Phase 6).

Architecture:
  Raw URL -> Deterministic Character / Byte-Token IDs [B, 160] + 6-dim Aux Risk Vector [B, 6]
  -> Trainable Embedding(256, 32) -> Conv1D(64, k=3, ReLU) -> Conv1D(64, k=5, ReLU)
  -> GlobalMaxPooling1D -> Dense(64, ReLU) -> Concat(Aux 6) -> Linear(1)

Zero Transformer, Word2Vec, FastText, GloVe, or Teacher dependencies at inference time.
Designed for < 5 ms CPU inference and true browser-local ONNX Runtime Web execution.
"""
from typing import Dict, List, Optional, Tuple
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

MAX_CHAR_LEN: int = 160
CHAR_VOCAB_SIZE: int = 128  # 0=<PAD>, 1=<UNK>, 2..96=printable ASCII (32..126), 97..127=UTF-8 high byte buckets


def encode_raw_url_chars(raw_url: str, max_len: int = MAX_CHAR_LEN) -> np.ndarray:
    """
    Encodes a raw URL string directly into deterministic integer IDs [max_len] (int64)
    without external vocabulary files, stopwords, or transformer tokenizers.
    """
    cleaned = (raw_url or "").strip().lower()
    ids = np.zeros((max_len,), dtype=np.int64)
    if not cleaned:
        return ids

    raw_bytes = cleaned.encode("utf-8", errors="replace")[:max_len]
    for i, b in enumerate(raw_bytes):
        if 32 <= b <= 126:
            ids[i] = b - 30  # maps printable ASCII 32..126 -> 2..96
        else:
            ids[i] = 97 + (b % 31)  # maps non-ASCII UTF-8 bytes -> 97..127
    return ids


def encode_url_batch_chars(urls: List[str], max_len: int = MAX_CHAR_LEN) -> np.ndarray:
    """Encodes a list of raw URLs into [B, max_len] int64 array."""
    out = np.zeros((len(urls), max_len), dtype=np.int64)
    for i, u in enumerate(urls):
        out[i] = encode_raw_url_chars(u, max_len=max_len)
    return out


class StandaloneRawStudent1DCNN(nn.Module):
    """Self-contained raw-URL 1D CNN student for standalone CPU and browser-edge ONNX."""

    def __init__(
        self,
        vocab_size: int = CHAR_VOCAB_SIZE,
        embed_dim: int = 32,
        conv_filters: int = 64,
        hidden_dim: int = 64,
        aux_dim: int = 6,
        dropout_rate: float = 0.15,
    ):
        super().__init__()
        self.vocab_size = vocab_size
        self.embed_dim = embed_dim
        self.conv_filters = conv_filters
        self.hidden_dim = hidden_dim
        self.aux_dim = aux_dim

        self.embedding = nn.Embedding(vocab_size, embed_dim, padding_idx=0)
        self.conv1 = nn.Conv1d(embed_dim, conv_filters, kernel_size=3, padding=1)
        self.conv2 = nn.Conv1d(conv_filters, conv_filters, kernel_size=5, padding=2)
        self.dropout = nn.Dropout(dropout_rate)
        self.fc1 = nn.Linear(conv_filters, hidden_dim)
        self.fc_out = nn.Linear(hidden_dim + aux_dim, 1)

    def forward(self, char_ids: torch.Tensor, aux: Optional[torch.Tensor] = None) -> torch.Tensor:
        """
        Args:
            char_ids: [B, L] int64 character/byte IDs (0 = pad)
            aux: [B, aux_dim] float32 auxiliary guard features
        Returns:
            logits: [B, 1] float32
        """
        valid_mask = (char_ids != 0).unsqueeze(1).to(torch.float32)  # [B, 1, L]
        emb = self.embedding(char_ids).transpose(1, 2)  # [B, E, L]
        h = F.relu(self.conv1(emb)) * valid_mask
        h = F.relu(self.conv2(h)) * valid_mask
        pooled = torch.max(h, dim=-1)[0]  # [B, conv_filters]
        hidden = F.relu(self.fc1(self.dropout(pooled)))  # [B, hidden_dim]
        if self.aux_dim > 0:
            if aux is None:
                aux = torch.zeros((char_ids.size(0), self.aux_dim), dtype=torch.float32, device=char_ids.device)
            feat = torch.cat([hidden, aux], dim=-1)
        else:
            feat = hidden
        return self.fc_out(feat)

    def get_config(self) -> Dict[str, int]:
        return {
            "vocab_size": self.vocab_size,
            "embed_dim": self.embed_dim,
            "conv_filters": self.conv_filters,
            "hidden_dim": self.hidden_dim,
            "aux_dim": self.aux_dim,
            "max_char_len": MAX_CHAR_LEN,
        }
