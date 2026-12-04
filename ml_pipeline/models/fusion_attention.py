"""
Scaled Dot-Product Fusion Attention Layer (PyTorch).
Combines static embeddings (300d) and contextual transformer representations (128d).
Outputs both the fused sequence representation and normalized token attention weights
for transparent token-level explainability.
"""
from typing import Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F


class FusionAttentionModule(nn.Module):
    """
    PyTorch Scaled Dot-Product Fusion Attention Module.
    Computes multi-head attention over concatenated multi-embedding sequence representations
    and extracts normalized token attention weights in [0, 1].
    """

    def __init__(self, input_dim: int = 428, hidden_dim: int = 128, n_heads: int = 4):
        super().__init__()
        self.input_dim = input_dim
        self.hidden_dim = hidden_dim
        self.n_heads = n_heads
        self.head_dim = hidden_dim // n_heads

        self.q_proj = nn.Linear(input_dim, hidden_dim)
        self.k_proj = nn.Linear(input_dim, hidden_dim)
        self.v_proj = nn.Linear(input_dim, hidden_dim)
        self.out_proj = nn.Linear(hidden_dim, input_dim)
        self.norm = nn.LayerNorm(input_dim)
        self.scale = 1.0 / float(np.sqrt(self.head_dim))

    def forward(
        self,
        x: torch.Tensor,
        key_padding_mask: Optional[torch.Tensor] = None,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        Args:
            x: [batch, seq_len, input_dim]
            key_padding_mask: [batch, seq_len] (True where padded)
        Returns:
            fused: [batch, seq_len, input_dim]
            token_weights: [batch, seq_len] normalized to [0, 1] (0 at padded positions)
        """
        B, S, _ = x.shape

        Q = self.q_proj(x).view(B, S, self.n_heads, self.head_dim).transpose(1, 2)
        K = self.k_proj(x).view(B, S, self.n_heads, self.head_dim).transpose(1, 2)
        V = self.v_proj(x).view(B, S, self.n_heads, self.head_dim).transpose(1, 2)

        scores = torch.matmul(Q, K.transpose(-2, -1)) * self.scale  # [B, heads, S, S]

        safe_mask = None
        if key_padding_mask is not None:
            safe_mask = key_padding_mask.clone()
            # Ensure at least position 0 is unmasked to avoid NaN softmax on all-pad edge cases
            all_masked = safe_mask.all(dim=-1)
            if all_masked.any():
                safe_mask[all_masked, 0] = False
            scores = scores.masked_fill(safe_mask.unsqueeze(1).unsqueeze(2), -1e9)

        attn_weights = F.softmax(scores, dim=-1)  # [B, heads, S, S]
        context = torch.matmul(attn_weights, V)  # [B, heads, S, head_dim]
        context = context.transpose(1, 2).contiguous().view(B, S, self.hidden_dim)

        out = self.norm(x + self.out_proj(context))

        # Average attention received across heads and query tokens: [B, S]
        token_importance = attn_weights.mean(dim=(1, 2))
        if safe_mask is not None:
            token_importance = token_importance.masked_fill(safe_mask, 0.0)

        w_min = token_importance.min(dim=-1, keepdim=True)[0]
        w_max = token_importance.max(dim=-1, keepdim=True)[0]
        norm_token_weights = (token_importance - w_min) / (w_max - w_min + 1e-7)
        if safe_mask is not None:
            norm_token_weights = norm_token_weights.masked_fill(safe_mask, 0.0)

        return out, norm_token_weights
