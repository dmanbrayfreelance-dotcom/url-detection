"""
Phase 4 Teacher Model & Checkpoint Tests.
Verifies:
  - Placeholder NumPy classes & marker strings are deleted
  - Both trained teacher checkpoints (.pt) exist and are > 1 MB
  - load_teacher_checkpoint loads real PyTorch weights and fails loudly if missing
  - Forward pass produces valid probabilities and zero-masked pad attention weights
"""
import pathlib
import numpy as np
import pytest

from ml_pipeline.config import CHECKPOINTS_DIR
from ml_pipeline.models import fusion_attention, student_distiller, trackphish_1dcnn
from ml_pipeline.models.trackphish_1dcnn import load_teacher_checkpoint


def test_no_placeholder_classes_or_markers():
    assert not hasattr(fusion_attention, "NumpyFusionAttention")
    assert not hasattr(trackphish_1dcnn, "NumpyTrackPhish1DCNN")
    assert not hasattr(student_distiller, "CompactStudentNumpy")

    src_root = pathlib.Path(__file__).resolve().parent.parent / "ml_pipeline"
    for py in src_root.rglob("*.py"):
        txt = py.read_text(encoding="utf-8")
        assert "TRACKPHISH_TEACHER_WEIGHTS_NUMPY_FORMAT_V1" not in txt, f"Found marker in {py}"
        assert "ONNX_STUDENT_FALLBACK_MODE" not in txt, f"Found marker in {py}"


def test_real_checkpoints_exist_and_load():
    for fname, exp_aux in [
        ("trackphish_teacher_paper.pt", 0),
        ("trackphish_teacher_enhanced.pt", 6),
    ]:
        ckpt = CHECKPOINTS_DIR / fname
        assert ckpt.exists(), f"Missing checkpoint: {ckpt}"
        assert ckpt.stat().st_size > 1_000_000, f"Checkpoint too small ({ckpt.stat().st_size} bytes): {ckpt}"

        model = load_teacher_checkpoint(ckpt, device="cpu")
        assert model.aux_dim == exp_aux

        # Verify forward inference with 3 real tokens and 125 padded positions
        in_dim = getattr(model, "input_dim", 428)
        x = np.zeros((128, in_dim), dtype=np.float32)
        x[:3] = np.random.default_rng(42).normal(size=(3, in_dim)).astype(np.float32)
        aux = np.zeros(6, dtype=np.float32) if exp_aux > 0 else None
        prob, attn = model.predict_url(x, aux)
        assert 0.0 < prob < 1.0
        assert attn.shape == (128,)
        assert np.allclose(attn[3:], 0.0)


def test_missing_checkpoint_fails_loudly(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_teacher_checkpoint(tmp_path / "does_not_exist.pt")
