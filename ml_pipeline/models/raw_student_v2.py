"""
Generalization-Improved Standalone Raw-URL Student Model (Phase 10 — V2).

Key anti-shortcut design over V1 (raw_student.py):
  - Canonicalizes URL scheme ('http://', 'https://') and optional leading 'www.'
    prefix inside byte/character encoding ONLY so UCI PhiUSIIL's 100%-HTTPS/www
    homepage artifact cannot act as a phishing/benign shortcut.
  - Preserves original raw URL strings untouched for the 6-dim auxiliary security
    guards (`aux_features`), plus lightweight structural robustness (`dropout=0.25`).
  - Identical tensor interface (`char_ids: [B, 160] int64`, `aux_features: [B, 6] float32`)
    so Chrome MV3 WASM & FastAPI InferenceService swap seamlessly.
"""
import re
from typing import Dict, List, Optional
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

MAX_CHAR_LEN: int = 160
CHAR_VOCAB_SIZE: int = 128

_SCHEME_WWW_RE = re.compile(r"^https?://(?:www\.)?", re.IGNORECASE)
_BARE_WWW_RE = re.compile(r"^www\.", re.IGNORECASE)


def canonicalize_url_for_cnn(raw_url: str) -> str:
    """
    Canonicalizes leading scheme ('http://', 'https://') and optional 'www.'
    solely for character CNN invariance across protocol/bare-domain benchmarks.
    Note: Original unmodified raw_url is always preserved for security guards.
    """
    cleaned = (raw_url or "").strip().lower()
    if not cleaned:
        return ""
    without_scheme = _SCHEME_WWW_RE.sub("", cleaned, count=1)
    if without_scheme == cleaned:
        without_scheme = _BARE_WWW_RE.sub("", cleaned, count=1)
    return without_scheme.rstrip("/")


def encode_canonical_url_chars(raw_url: str, max_len: int = MAX_CHAR_LEN) -> np.ndarray:
    """Encodes scheme/www-canonicalized URL into deterministic [max_len] int64 IDs."""
    canon = canonicalize_url_for_cnn(raw_url)
    ids = np.zeros((max_len,), dtype=np.int64)
    if not canon:
        return ids
    raw_bytes = canon.encode("utf-8", errors="replace")[:max_len]
    for i, b in enumerate(raw_bytes):
        if 32 <= b <= 126:
            ids[i] = b - 30
        else:
            ids[i] = 97 + (b % 31)
    return ids


def encode_canonical_batch_chars(urls: List[str], max_len: int = MAX_CHAR_LEN) -> np.ndarray:
    out = np.zeros((len(urls), max_len), dtype=np.int64)
    for i, u in enumerate(urls):
        out[i] = encode_canonical_url_chars(u, max_len=max_len)
    return out


class StandaloneRawStudentV2(nn.Module):
    """Multi-scale canonicalized raw-URL 1D CNN student (Phase 10 V2)."""

    def __init__(
        self,
        vocab_size: int = CHAR_VOCAB_SIZE,
        embed_dim: int = 32,
        conv_filters: int = 64,
        hidden_dim: int = 64,
        aux_dim: int = 6,
        dropout_rate: float = 0.25,
    ):
        super().__init__()
        self.vocab_size = vocab_size
        self.embed_dim = embed_dim
        self.conv_filters = conv_filters
        self.hidden_dim = hidden_dim
        self.aux_dim = aux_dim
        self.dropout_rate = dropout_rate

        self.embedding = nn.Embedding(vocab_size, embed_dim, padding_idx=0)
        self.conv1 = nn.Conv1d(embed_dim, conv_filters, kernel_size=3, padding=1)
        self.conv2 = nn.Conv1d(conv_filters, conv_filters, kernel_size=5, padding=2)
        self.dropout = nn.Dropout(dropout_rate)
        self.fc1 = nn.Linear(conv_filters, hidden_dim)
        self.fc_out = nn.Linear(hidden_dim + aux_dim, 1)

    def forward(self, char_ids: torch.Tensor, aux: Optional[torch.Tensor] = None) -> torch.Tensor:
        valid_mask = (char_ids != 0).unsqueeze(1).to(torch.float32)
        emb = self.embedding(char_ids).transpose(1, 2)
        h = F.relu(self.conv1(emb)) * valid_mask
        h = F.relu(self.conv2(h)) * valid_mask
        pooled = torch.max(h, dim=-1)[0]
        hidden = F.relu(self.fc1(self.dropout(pooled)))
        if self.aux_dim > 0:
            if aux is None:
                aux = torch.zeros((char_ids.size(0), self.aux_dim), dtype=torch.float32, device=char_ids.device)
            feat = torch.cat([hidden, self.dropout(aux)], dim=-1)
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
            "canonicalized_cnn_input": 1,
        }
