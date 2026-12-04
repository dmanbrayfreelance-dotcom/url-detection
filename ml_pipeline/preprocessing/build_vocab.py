"""
Vocabulary Builder for TrackPhish Enhanced.
Builds token vocabulary strictly from the training split (`data/processed/train.csv`)
to guarantee zero test/validation leakage, and saves it to `ml_pipeline/artifacts/vocab.json`.
"""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from typing import Dict

from ..config import ARTIFACTS_DIR, DATA_DIR, DEFAULT_MODEL_CONFIG
from .url_sanitizer import URLSanitizer

TRAIN_CSV = DATA_DIR / "processed" / "train.csv"
VOCAB_PATH = ARTIFACTS_DIR / "vocab.json"


def build_vocab(
    train_csv: Path = TRAIN_CSV,
    vocab_path: Path = VOCAB_PATH,
    max_vocab_size: int = DEFAULT_MODEL_CONFIG.vocab_size,
    min_freq: int = 2,
    mode: str = "paper",
) -> Dict:
    if not train_csv.exists():
        raise FileNotFoundError(f"Training split not found at {train_csv}")

    sanitizer = URLSanitizer(
        max_sequence_length=DEFAULT_MODEL_CONFIG.max_sequence_length,
        remove_stopwords=(mode == "paper"),
    )
    counter: Counter = Counter()
    total_urls = 0
    total_tokens = 0

    with open(train_csv, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            total_urls += 1
            if mode == "enhanced":
                tokens = sanitizer.get_enhanced_token_strings(row["url"], pad=False)
            else:
                tokens = sanitizer.get_token_strings(row["url"], include_delimiters=False, pad=False)
            counter.update(tokens)
            total_tokens += len(tokens)

    token_to_id: Dict[str, int] = {"<PAD>": 0, "<UNK>": 1}
    for tok, freq in counter.most_common():
        if freq < min_freq:
            continue
        if len(token_to_id) >= max_vocab_size:
            break
        if tok not in token_to_id:
            token_to_id[tok] = len(token_to_id)

    payload = {
        "metadata": {
            "source_split": str(train_csv.relative_to(DATA_DIR.parent)).replace("\\", "/"),
            "train_urls": total_urls,
            "total_token_occurrences": total_tokens,
            "unique_tokens_seen": len(counter),
            "vocab_size": len(token_to_id),
            "max_vocab_size": max_vocab_size,
            "min_freq": min_freq,
            "mode": mode,
            "remove_stopwords": mode == "paper",
            "top_20_tokens": counter.most_common(20),
        },
        "token_to_id": token_to_id,
    }

    vocab_path.parent.mkdir(parents=True, exist_ok=True)
    with open(vocab_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Build training-only URL token vocabulary.")
    parser.add_argument("--train-csv", type=Path, default=TRAIN_CSV)
    parser.add_argument("--out", type=Path, default=VOCAB_PATH)
    parser.add_argument("--max-vocab", type=int, default=DEFAULT_MODEL_CONFIG.vocab_size)
    parser.add_argument("--min-freq", type=int, default=2)
    parser.add_argument("--mode", choices=["paper", "enhanced"], default="paper")
    args = parser.parse_args()

    out_path = args.out
    if args.mode == "enhanced" and out_path == VOCAB_PATH:
        out_path = ARTIFACTS_DIR / "vocab_enhanced.json"

    payload = build_vocab(args.train_csv, out_path, args.max_vocab, args.min_freq, mode=args.mode)
    print(json.dumps(payload["metadata"], indent=2))


if __name__ == "__main__":
    main()
