"""
Knowledge Distillation and ONNX Export for TrackPhish Student Model.
Distills the trained multi-embedding teacher model into a compact, low-latency student,
exports to ONNX (FP32 and INT8 dynamic quantized), and runs ONNX Runtime inference.

No placeholder marker files or random-weight NumPy fallbacks remain.
"""
import tempfile
import time
from pathlib import Path
from typing import Optional, Tuple

import numpy as np
import onnx
import torch
import torch.nn as nn
import torch.nn.functional as F

from ..config import DEFAULT_MODEL_CONFIG, ONNX_DIR

try:
    import onnxruntime as ort
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from onnxruntime.quantization.shape_inference import quant_pre_process
    HAS_ONNX_RUNTIME = True
except ImportError:
    HAS_ONNX_RUNTIME = False


class StudentTrackPhishTorch(nn.Module):
    """Compact PyTorch student model for ONNX export and knowledge distillation."""

    def __init__(
        self,
        input_dim: int = DEFAULT_MODEL_CONFIG.total_embedding_dim,
        student_filters: int = DEFAULT_MODEL_CONFIG.student_filters,
        kernel_size: int = DEFAULT_MODEL_CONFIG.student_kernel,
        student_dim: int = DEFAULT_MODEL_CONFIG.student_dim,
        aux_dim: int = 6,
    ):
        super().__init__()
        self.input_dim = input_dim
        self.student_filters = student_filters
        self.kernel_size = kernel_size
        self.student_dim = student_dim
        self.aux_dim = aux_dim

        self.conv1 = nn.Conv1d(
            in_channels=input_dim,
            out_channels=student_filters,
            kernel_size=kernel_size,
            padding=kernel_size // 2,
        )
        self.fc1 = nn.Linear(student_filters, student_dim)
        self.fc_out = nn.Linear(student_dim + aux_dim, 1)

    def forward(self, x: torch.Tensor, aux: Optional[torch.Tensor] = None) -> torch.Tensor:
        valid_mask = (x.abs().sum(dim=-1) > 0).unsqueeze(1).to(x.dtype)  # [B, 1, S]
        x_t = x.transpose(1, 2)  # [B, D, S]
        c1 = F.relu(self.conv1(x_t)) * valid_mask
        pooled = torch.max(c1, dim=-1)[0]  # [B, student_filters]
        hidden = F.relu(self.fc1(pooled))  # [B, student_dim]
        if self.aux_dim > 0:
            if aux is None:
                aux = torch.zeros((x.size(0), self.aux_dim), dtype=x.dtype, device=x.device)
            feat = torch.cat([hidden, aux], dim=-1)
        else:
            feat = hidden
        return self.fc_out(feat)


def load_student_checkpoint(checkpoint_path: Path, device: str = "cpu") -> StudentTrackPhishTorch:
    """Loads a trained StudentTrackPhishTorch PyTorch checkpoint; fails loudly if missing or invalid."""
    ckpt_path = Path(checkpoint_path)
    if not ckpt_path.exists():
        raise FileNotFoundError(
            f"Trained student PyTorch checkpoint not found at {ckpt_path}. "
            f"Run `python -m ml_pipeline.training.distill` first."
        )
    payload = torch.load(str(ckpt_path), map_location=device, weights_only=False)
    if not isinstance(payload, dict) or "model_state_dict" not in payload:
        raise ValueError(f"Invalid student checkpoint format at {ckpt_path}")

    cfg = payload.get("model_kwargs", {})
    model = StudentTrackPhishTorch(**cfg)
    model.load_state_dict(payload["model_state_dict"])
    model.to(device)
    model.eval()
    return model


class DistillationLoss(nn.Module):
    """Distillation Loss: alpha * T^2 * BCE_soft(Student/T, sigmoid(Teacher/T)) + (1 - alpha) * BCE(Student, y)."""

    def __init__(self, temperature: float = 3.0, alpha: float = 0.6, pos_weight: Optional[torch.Tensor] = None):
        super().__init__()
        self.temperature = temperature
        self.alpha = alpha
        self.bce = nn.BCEWithLogitsLoss(pos_weight=pos_weight)

    def forward(
        self,
        student_logits: torch.Tensor,
        teacher_logits: torch.Tensor,
        targets: torch.Tensor,
    ) -> torch.Tensor:
        t = self.temperature
        p_t = torch.sigmoid(teacher_logits / t)
        kd_loss = F.binary_cross_entropy_with_logits(student_logits / t, p_t) * (t * t)
        hard_loss = self.bce(student_logits, targets)
        return self.alpha * kd_loss + (1.0 - self.alpha) * hard_loss


class DistillationManager:
    """Manages trained Student ONNX export, INT8 quantization, and ONNX Runtime inference."""

    def __init__(
        self,
        onnx_dir: Path = ONNX_DIR,
        prefer_int8: bool = True,
        require_int8: bool = False,
    ):
        self.onnx_dir = Path(onnx_dir)
        self.fp32_path = self.onnx_dir / "trackphish_student.onnx"
        self.int8_path = self.onnx_dir / "trackphish_student_int8.onnx"
        self.prefer_int8 = prefer_int8
        self.require_int8 = require_int8
        self._session = None
        self._loaded_path: Optional[Path] = None

    def _get_model_path(self) -> Path:
        if self.require_int8:
            if self.int8_path.exists():
                return self.int8_path
            raise FileNotFoundError(
                f"Required INT8 ONNX student model not found at {self.int8_path}. "
                f"Run `python -m ml_pipeline.training.distill` first (no random-weight fallback)."
            )
        if self.prefer_int8:
            if self.int8_path.exists():
                return self.int8_path
            if self.fp32_path.exists():
                return self.fp32_path
        elif self.fp32_path.exists():
            return self.fp32_path

        expected = self.int8_path if self.prefer_int8 else self.fp32_path
        raise FileNotFoundError(
            f"Trained ONNX student model not found at {expected}. "
            f"Run `python -m ml_pipeline.training.distill` first."
        )

    def ensure_ready(self) -> Path:
        """Validates model existence and loads the ONNX Runtime session immediately."""
        self._get_session()
        assert self._loaded_path is not None
        return self._loaded_path

    def _get_session(self):
        if not HAS_ONNX_RUNTIME:
            raise RuntimeError("onnxruntime is not installed.")
        target = self._get_model_path()
        if self._session is None or self._loaded_path != target:
            self._session = ort.InferenceSession(str(target), providers=["CPUExecutionProvider"])
            self._loaded_path = target
        return self._session

    def export_student_to_onnx(
        self,
        student: StudentTrackPhishTorch,
        input_dim: Optional[int] = None,
        seq_len: int = DEFAULT_MODEL_CONFIG.max_sequence_length,
    ) -> Path:
        """Exports a trained PyTorch student model to FP32 ONNX and validates with onnx.checker."""
        self.onnx_dir.mkdir(parents=True, exist_ok=True)
        student.eval()
        in_dim = input_dim or student.input_dim
        dummy_x = torch.randn(1, seq_len, in_dim, dtype=torch.float32)
        dummy_aux = torch.zeros(1, student.aux_dim, dtype=torch.float32)

        torch.onnx.export(
            student,
            (dummy_x, dummy_aux),
            str(self.fp32_path),
            input_names=["token_sequence", "aux_features"],
            output_names=["logits"],
            dynamic_axes={
                "token_sequence": {0: "batch_size"},
                "aux_features": {0: "batch_size"},
                "logits": {0: "batch_size"},
            },
            opset_version=14,
            dynamo=False,
        )
        onnx.checker.check_model(str(self.fp32_path))
        return self.fp32_path

    def quantize_student_to_int8(self) -> Path:
        """Dynamically quantizes the FP32 ONNX student to INT8 (`trackphish_student_int8.onnx`)."""
        if not HAS_ONNX_RUNTIME:
            raise RuntimeError("onnxruntime is not installed.")
        if not self.fp32_path.exists():
            raise FileNotFoundError(
                f"Missing FP32 ONNX model at {self.fp32_path}; export FP32 ONNX before INT8 quantization."
            )

        self.onnx_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp_dir:
            prep_path = Path(tmp_dir) / "student_preprocessed.onnx"
            quant_pre_process(str(self.fp32_path), str(prep_path), skip_symbolic_shape=True)
            quantize_dynamic(
                model_input=str(prep_path),
                model_output=str(self.int8_path),
                weight_type=QuantType.QUInt8,
            )

        onnx.checker.check_model(str(self.int8_path))
        ort.InferenceSession(str(self.int8_path), providers=["CPUExecutionProvider"])
        return self.int8_path

    def predict_batch(
        self,
        token_embeddings_batch: np.ndarray,
        aux_features_batch: np.ndarray,
    ) -> Tuple[np.ndarray, float]:
        """Runs batched ONNX Runtime inference returning (logits [B, 1], latency_ms)."""
        session = self._get_session()
        t0 = time.perf_counter()
        seq_in = token_embeddings_batch.astype(np.float32, copy=False)
        aux_in = aux_features_batch.astype(np.float32, copy=False)
        inputs = {
            session.get_inputs()[0].name: seq_in,
            session.get_inputs()[1].name: aux_in,
        }
        logits = session.run(None, inputs)[0]
        latency_ms = (time.perf_counter() - t0) * 1000.0
        return logits, latency_ms

    def run_student_inference(self, token_embeddings: np.ndarray, aux_features: np.ndarray) -> Tuple[float, float]:
        """Executes real ONNX Runtime single-URL student inference. Fails loudly if ONNX artifact missing."""
        logits, latency_ms = self.predict_batch(
            token_embeddings[np.newaxis, :, :],
            aux_features[np.newaxis, :],
        )
        logit = float(logits[0, 0])
        prob = float(1.0 / (1.0 + np.exp(-np.clip(logit, -60.0, 60.0))))
        return prob, round(latency_ms, 2)
