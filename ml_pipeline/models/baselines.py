"""
Baseline & Ablation Sequence Classifiers for Phase 5.

Supports all required experiments on cached multi-embedding tensors:
  - LSTM (`URLSequenceLSTM`)
  - RNN (`URLSequenceRNN`)
  - Configurable CNN / Attention-CNN (`TrackPhishAblationModel`):
      * Traditional embeddings (300d) + CNN
      * Transformer embeddings (128d) + CNN
      * Combined embeddings (428d) + CNN (without fusion attention)
      * Combined embeddings (428d) + Fusion Attention + CNN
      * Single-embedding models (Word2Vec 100d, FastText 100d, GloVe 100d, BERT 43d, RoBERTa 43d, GPT-2 42d, XLM-R 48d)
"""
from typing import Optional, Tuple
import torch
import torch.nn as nn
import torch.nn.functional as F

from .fusion_attention import FusionAttentionModule


class URLSequenceLSTM(nn.Module):
    """LSTM baseline operating over multi-embedding sequence [B, S, D]."""

    def __init__(self, input_dim: int = 428, hidden_dim: int = 128, dropout_rate: float = 0.2):
        super().__init__()
        self.lstm = nn.LSTM(input_dim, hidden_dim, batch_first=True, bidirectional=False)
        self.dropout = nn.Dropout(dropout_rate)
        self.fc1 = nn.Linear(hidden_dim, 128)
        self.classifier = nn.Linear(128, 1)

    def forward(self, x: torch.Tensor, aux: Optional[torch.Tensor] = None) -> Tuple[torch.Tensor, None]:
        out, _ = self.lstm(x)
        mask = (x.abs().sum(dim=-1) > 0).unsqueeze(-1).float()
        pooled = (out * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1.0)
        h = F.relu(self.fc1(self.dropout(pooled)))
        return self.classifier(h), None


class URLSequenceRNN(nn.Module):
    """Vanilla RNN baseline operating over multi-embedding sequence [B, S, D]."""

    def __init__(self, input_dim: int = 428, hidden_dim: int = 128, dropout_rate: float = 0.2):
        super().__init__()
        self.rnn = nn.RNN(input_dim, hidden_dim, nonlinearity="tanh", batch_first=True)
        self.dropout = nn.Dropout(dropout_rate)
        self.fc1 = nn.Linear(hidden_dim, 128)
        self.classifier = nn.Linear(128, 1)

    def forward(self, x: torch.Tensor, aux: Optional[torch.Tensor] = None) -> Tuple[torch.Tensor, None]:
        out, _ = self.rnn(x)
        mask = (x.abs().sum(dim=-1) > 0).unsqueeze(-1).float()
        pooled = (out * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1.0)
        h = F.relu(self.fc1(self.dropout(pooled)))
        return self.classifier(h), None


class TrackPhishAblationCNN(nn.Module):
    """Configurable 1D CNN supporting arbitrary embedding dimension and optional Fusion Attention."""

    def __init__(
        self,
        input_dim: int,
        use_attention: bool = False,
        cnn_filters: int = 128,
        kernel_size: int = 3,
        dense_dim_1: int = 256,
        dense_dim_2: int = 128,
        dropout_rate: float = 0.2,
    ):
        super().__init__()
        self.use_attention = use_attention
        self.attention = FusionAttentionModule(input_dim=input_dim, hidden_dim=128, n_heads=4) if use_attention else None
        self.conv1 = nn.Conv1d(input_dim, cnn_filters, kernel_size=kernel_size, padding=kernel_size // 2)
        self.conv2 = nn.Conv1d(cnn_filters, cnn_filters, kernel_size=kernel_size, padding=kernel_size // 2)
        self.dense1 = nn.Linear(cnn_filters, dense_dim_1)
        self.dropout = nn.Dropout(dropout_rate)
        self.dense2 = nn.Linear(dense_dim_1, dense_dim_2)
        self.classifier = nn.Linear(dense_dim_2, 1)

    def forward(self, x: torch.Tensor, aux: Optional[torch.Tensor] = None) -> Tuple[torch.Tensor, Optional[torch.Tensor]]:
        pad_mask = x.abs().sum(dim=-1) == 0
        attn_w = None
        feat = x
        if self.attention is not None:
            feat, attn_w = self.attention(x, key_padding_mask=pad_mask)
            feat = feat.masked_fill(pad_mask.unsqueeze(-1), 0.0)
        h = F.relu(self.conv1(feat.transpose(1, 2)))
        h = F.relu(self.conv2(h))
        pooled = torch.max(h, dim=-1)[0]
        d1 = self.dropout(F.relu(self.dense1(pooled)))
        d2 = F.relu(self.dense2(d1))
        return self.classifier(d2), attn_w
