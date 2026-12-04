"""
TrackPhish 1D CNN Architecture (PyTorch).
Based on IEEE TIFS 2025: "TrackPhish: A Multi-Embedding Attention-Enhanced 1D CNN Model for Phishing URL Detection".

Architecture:
  Fusion Attention (428d) -> Conv1D(128, k=3, ReLU) -> Conv1D(128, k=3, ReLU)
  -> GlobalMaxPooling1D -> Dense(256, ReLU) -> Dropout(0.2) -> Dense(128, ReLU)
  -> [Optional 6-dim Aux Risk Concat] -> Linear(1) (logits; Sigmoid at inference).

Supports both:
  - Paper variant (`aux_dim=0`)
  - Enhanced variant (`aux_dim=6`)
No random-weight NumPy placeholder classes remain; inference requires a trained checkpoint.
"""
from pathlib import Path
from typing import Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from .fusion_attention import FusionAttentionModule


class TrackPhish1DCNN(nn.Module):
    """PyTorch implementation of the TrackPhish Multi-Embedding Attention 1D CNN."""

    def __init__(
        self,
        input_dim: int = 428,
        cnn_filters_1: int = 128,
        cnn_filters_2: int = 128,
        kernel_size: int = 3,
        dense_dim_1: int = 256,
        dropout_rate: float = 0.2,
        dense_dim_2: int = 128,
        aux_dim: int = 6,
    ):
        super().__init__()
        self.input_dim = input_dim
        self.cnn_filters_1 = cnn_filters_1
        self.cnn_filters_2 = cnn_filters_2
        self.kernel_size = kernel_size
        self.dense_dim_1 = dense_dim_1
        self.dropout_rate = dropout_rate
        self.dense_dim_2 = dense_dim_2
        self.aux_dim = aux_dim

        self.attention = FusionAttentionModule(input_dim=input_dim, hidden_dim=128)

        # Conv1D expects [Batch, Channels, Length]
        self.conv1 = nn.Conv1d(
            in_channels=input_dim,
            out_channels=cnn_filters_1,
            kernel_size=kernel_size,
            padding=kernel_size // 2,
        )
        self.conv2 = nn.Conv1d(
            in_channels=cnn_filters_1,
            out_channels=cnn_filters_2,
            kernel_size=kernel_size,
            padding=kernel_size // 2,
        )

        self.dense1 = nn.Linear(cnn_filters_2, dense_dim_1)
        self.dropout = nn.Dropout(dropout_rate)
        self.dense2 = nn.Linear(dense_dim_1, dense_dim_2)
        self.classifier = nn.Linear(dense_dim_2 + aux_dim, 1)

    def forward(
        self,
        x: torch.Tensor,
        aux: Optional[torch.Tensor] = None,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        Args:
            x: [Batch, SeqLen, InputDim]
            aux: [Batch, AuxDim] (required when self.aux_dim > 0)
        Returns:
            logits: [Batch, 1]
            attention_weights: [Batch, SeqLen]
        """
        pad_mask = x.abs().sum(dim=-1) == 0  # [Batch, SeqLen]
        fused, attn_weights = self.attention(x, key_padding_mask=pad_mask)

        # Zero out padded positions before convolution so padding cannot trigger filters
        if pad_mask is not None:
            fused = fused.masked_fill(pad_mask.unsqueeze(-1), 0.0)

        fused_transposed = fused.transpose(1, 2)  # [B, D, S]
        c1 = F.relu(self.conv1(fused_transposed))
        c2 = F.relu(self.conv2(c1))

        pooled = torch.max(c2, dim=-1)[0]  # [B, cnn_filters_2]

        d1 = F.relu(self.dense1(pooled))
        d1_drop = self.dropout(d1)
        d2 = F.relu(self.dense2(d1_drop))

        if self.aux_dim > 0:
            if aux is None:
                aux = torch.zeros((x.size(0), self.aux_dim), dtype=x.dtype, device=x.device)
            combined = torch.cat([d2, aux], dim=-1)
        else:
            combined = d2

        logits = self.classifier(combined)
        return logits, attn_weights

    @torch.no_grad()
    def predict_url(
        self,
        token_embeddings: np.ndarray,
        aux_features: Optional[np.ndarray] = None,
    ) -> Tuple[float, np.ndarray]:
        """Single-URL inference returning (probability, attention_weights[seq_len])."""
        self.eval()
        device = next(self.parameters()).device
        x_t = torch.from_numpy(token_embeddings[np.newaxis, :, :].astype(np.float32)).to(device)
        aux_t = (
            torch.from_numpy(aux_features[np.newaxis, :].astype(np.float32)).to(device)
            if (self.aux_dim > 0 and aux_features is not None)
            else None
        )
        logits, attn = self.forward(x_t, aux_t)
        prob = float(torch.sigmoid(logits[0, 0]).item())
        return prob, attn[0].cpu().numpy()


def load_teacher_checkpoint(checkpoint_path: Path, device: str = "cpu") -> TrackPhish1DCNN:
    """
    Loads a trained TrackPhish1DCNN checkpoint from disk.
    Fails loudly with FileNotFoundError / ValueError if missing or invalid.
    """
    ckpt_path = Path(checkpoint_path)
    if not ckpt_path.exists():
        raise FileNotFoundError(
            f"Trained teacher checkpoint not found at {ckpt_path}. "
            f"Run `python -m ml_pipeline.training.train --epochs 10` first."
        )

    payload = torch.load(str(ckpt_path), map_location=device, weights_only=False)
    if not isinstance(payload, dict) or "model_state_dict" not in payload:
        raise ValueError(f"Invalid teacher checkpoint format at {ckpt_path}")

    cfg = payload.get("model_kwargs", {})
    model = TrackPhish1DCNN(**cfg)
    model.load_state_dict(payload["model_state_dict"])
    model.to(device)
    model.eval()
    return model
