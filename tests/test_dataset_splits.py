"""
Phase 1 Dataset Verification Tests.
Verifies processed train/val/test CSV splits exist, labels are binary 0/1,
and zero cross-split leakage exists (both raw URLs and normalized keys).
"""
import csv
from pathlib import Path
from ml_pipeline.data.prepare_dataset import normalize_url_key

PROCESSED_DIR = Path(__file__).resolve().parent.parent / "data" / "processed"


def _load_split(name: str):
    path = PROCESSED_DIR / f"{name}.csv"
    assert path.exists(), f"Missing split: {path}"
    with open(path, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return rows


def test_splits_exist_and_valid():
    train = _load_split("train")
    val = _load_split("val")
    test = _load_split("test")
    assert len(train) == 24000
    assert len(val) == 3000
    assert len(test) == 3000
    for split in (train, val, test):
        for r in split:
            assert r["url"].strip() != ""
            assert r["label"] in ("0", "1")


def test_zero_cross_split_leakage():
    train = _load_split("train")
    val = _load_split("val")
    test = _load_split("test")

    tr_raw = {r["url"] for r in train}
    va_raw = {r["url"] for r in val}
    te_raw = {r["url"] for r in test}
    assert len(tr_raw & va_raw) == 0
    assert len(tr_raw & te_raw) == 0
    assert len(va_raw & te_raw) == 0

    tr_norm = {normalize_url_key(r["url"]) for r in train}
    va_norm = {normalize_url_key(r["url"]) for r in val}
    te_norm = {normalize_url_key(r["url"]) for r in test}
    assert len(tr_norm & va_norm) == 0
    assert len(tr_norm & te_norm) == 0
    assert len(va_norm & te_norm) == 0
