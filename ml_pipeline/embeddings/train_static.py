"""
Train Real Static Embeddings (Word2Vec, FastText, GloVe) on Training Split Only.

Trains:
  1. Gensim Word2Vec (100-dim, Skip-Gram, window=5, min_count=2, seed=42)
     -> ml_pipeline/artifacts/embeddings/word2vec.model
  2. Gensim FastText (100-dim, char n-grams 3-6, window=5, min_count=2, seed=42)
     -> ml_pipeline/artifacts/embeddings/fasttext.model
  3. Co-occurrence GloVe (100-dim, Pennington et al. 2014 weighted log-bilinear
     factorization trained on training-split token co-occurrence matrix, seed=42)
     -> ml_pipeline/artifacts/embeddings/glove_100d.npz

Zero validation or test URLs are accessed during training.
"""
import argparse
import csv
import json
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import torch
from gensim.models import FastText, Word2Vec

from ..config import ARTIFACTS_DIR, DATA_DIR, DEFAULT_MODEL_CONFIG
from ..preprocessing.url_sanitizer import URLSanitizer

EMBEDDINGS_DIR = ARTIFACTS_DIR / "embeddings"
TRAIN_CSV = DATA_DIR / "processed" / "train.csv"
VOCAB_PATH = ARTIFACTS_DIR / "vocab.json"
SEED = 42


def load_training_corpus(train_csv: Path, mode: str = "paper") -> List[List[str]]:
    sanitizer = URLSanitizer(
        max_sequence_length=DEFAULT_MODEL_CONFIG.max_sequence_length,
        remove_stopwords=(mode == "paper"),
    )
    corpus: List[List[str]] = []
    with open(train_csv, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if mode == "enhanced":
                toks = sanitizer.get_enhanced_token_strings(row["url"], pad=False)
            else:
                toks = sanitizer.get_token_strings(row["url"], include_delimiters=False, pad=False)
            if toks:
                corpus.append(toks)
    return corpus


def train_word2vec(corpus: List[List[str]], out_path: Path, dim: int = 100) -> Word2Vec:
    t0 = time.perf_counter()
    model = Word2Vec(
        sentences=corpus,
        vector_size=dim,
        window=5,
        min_count=2,
        sg=1,  # Skip-Gram
        negative=10,
        epochs=20,
        workers=1,  # strict determinism with seed=42
        seed=SEED,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    model.save(str(out_path))
    print(f"[Word2Vec] Vocab={len(model.wv):,}, dim={dim}, time={time.perf_counter()-t0:.2f}s -> {out_path}")
    return model


def train_fasttext(corpus: List[List[str]], out_path: Path, dim: int = 100, bucket: int = 50000) -> FastText:
    t0 = time.perf_counter()
    model = FastText(
        sentences=corpus,
        vector_size=dim,
        window=5,
        min_count=2,
        min_n=DEFAULT_MODEL_CONFIG.subword_min_n,
        max_n=DEFAULT_MODEL_CONFIG.subword_max_n,
        bucket=bucket,
        sg=1,
        negative=10,
        epochs=20,
        workers=1,  # strict determinism with seed=42
        seed=SEED,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    model.save(str(out_path))
    print(f"[FastText] Vocab={len(model.wv):,}, dim={dim}, n-grams=3..6, bucket={bucket:,}, time={time.perf_counter()-t0:.2f}s -> {out_path}")
    return model


def train_glove_cooccurrence(
    corpus: List[List[str]],
    vocab_path: Path,
    out_path: Path,
    dim: int = 100,
    window: int = 5,
    epochs: int = 80,
    x_max: float = 100.0,
    alpha: float = 0.75,
) -> Dict[str, np.ndarray]:
    """
    Trains 100-dim GloVe embeddings via weighted least-squares factorization of the
    symmetric token co-occurrence matrix computed strictly on the training corpus.
    """
    t0 = time.perf_counter()
    vocab_data = json.loads(vocab_path.read_text(encoding="utf-8"))
    token_to_id: Dict[str, int] = vocab_data["token_to_id"]
    vocab_size = len(token_to_id)
    unk_id = token_to_id.get("<UNK>", 1)

    cooc: Dict[Tuple[int, int], float] = defaultdict(float)
    for sent in corpus:
        ids = [token_to_id.get(tok, unk_id) for tok in sent]
        n = len(ids)
        for i in range(n):
            wi = ids[i]
            for j in range(max(0, i - window), min(n, i + window + 1)):
                if i == j:
                    continue
                wj = ids[j]
                dist = abs(i - j)
                cooc[(wi, wj)] += 1.0 / dist

    if not cooc:
        raise RuntimeError("Empty co-occurrence matrix; cannot train GloVe.")

    pairs = list(cooc.keys())
    i_idx = torch.tensor([p[0] for p in pairs], dtype=torch.long)
    j_idx = torch.tensor([p[1] for p in pairs], dtype=torch.long)
    x_ij = torch.tensor([cooc[p] for p in pairs], dtype=torch.float32)
    weights = torch.clamp(x_ij / x_max, max=1.0).pow(alpha)
    log_x = torch.log(x_ij)

    torch.manual_seed(SEED)
    W = torch.nn.Embedding(vocab_size, dim)
    W_ctx = torch.nn.Embedding(vocab_size, dim)
    b = torch.nn.Embedding(vocab_size, 1)
    b_ctx = torch.nn.Embedding(vocab_size, 1)

    for emb in (W, W_ctx):
        torch.nn.init.uniform_(emb.weight, -0.5 / dim, 0.5 / dim)
    for bias in (b, b_ctx):
        torch.nn.init.zeros_(bias.weight)

    optimizer = torch.optim.Adam(
        list(W.parameters()) + list(W_ctx.parameters()) + list(b.parameters()) + list(b_ctx.parameters()),
        lr=0.05,
    )

    batch_size = 4096
    n_pairs = len(pairs)
    final_loss = 0.0
    for ep in range(epochs):
        perm = torch.randperm(n_pairs)
        ep_loss = 0.0
        for start in range(0, n_pairs, batch_size):
            idx = perm[start : start + batch_size]
            bi = i_idx[idx]
            bj = j_idx[idx]
            bw = weights[idx]
            blogx = log_x[idx]

            pred = (W(bi) * W_ctx(bj)).sum(dim=-1) + b(bi).squeeze(-1) + b_ctx(bj).squeeze(-1)
            loss = (bw * (pred - blogx) ** 2).mean()

            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            ep_loss += float(loss.item()) * len(idx)
        final_loss = ep_loss / n_pairs

    with torch.no_grad():
        vectors = (W.weight + W_ctx.weight).cpu().numpy().astype(np.float32)
        vectors[0] = 0.0  # <PAD> stays zero vector

    id_to_token = [None] * vocab_size
    for tok, tid in token_to_id.items():
        id_to_token[tid] = tok

    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_path,
        tokens=np.array(id_to_token, dtype=object),
        vectors=vectors,
    )
    print(
        f"[GloVe] Vocab={vocab_size:,}, pairs={n_pairs:,}, dim={dim}, "
        f"final_loss={final_loss:.5f}, time={time.perf_counter()-t0:.2f}s -> {out_path}"
    )
    return {tok: vectors[tid] for tok, tid in token_to_id.items()}


def sanity_check_neighbours(w2v: Word2Vec, ft: FastText, probe_words=("login", "paypal", "secure")) -> None:
    print("\n=== Nearest Neighbours Sanity Check ===")
    for word in probe_words:
        if word in w2v.wv:
            w2v_nn = [(w, round(s, 3)) for w, s in w2v.wv.most_similar(word, topn=5)]
        else:
            w2v_nn = ["<OOV>"]
        ft_nn = [(w, round(s, 3)) for w, s in ft.wv.most_similar(word, topn=5)]
        print(f"Token '{word}':")
        print(f"  Word2Vec top-5: {w2v_nn}")
        print(f"  FastText top-5: {ft_nn}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Train Word2Vec, FastText, and GloVe on train split.")
    parser.add_argument("--train-csv", type=Path, default=TRAIN_CSV)
    parser.add_argument("--vocab", type=Path, default=VOCAB_PATH)
    parser.add_argument("--out-dir", type=Path, default=EMBEDDINGS_DIR)
    parser.add_argument("--mode", choices=["paper", "enhanced"], default="paper")
    args = parser.parse_args()

    vocab_path = args.vocab
    if args.mode == "enhanced" and vocab_path == VOCAB_PATH:
        vocab_path = ARTIFACTS_DIR / "vocab_enhanced.json"
    suffix = "_enhanced" if args.mode == "enhanced" else ""

    corpus = load_training_corpus(args.train_csv, mode=args.mode)
    print(f"Loaded {len(corpus):,} non-empty training URLs ({args.mode}) from {args.train_csv}")

    w2v = train_word2vec(corpus, args.out_dir / f"word2vec{suffix}.model", dim=DEFAULT_MODEL_CONFIG.word2vec_dim)
    ft = train_fasttext(corpus, args.out_dir / f"fasttext{suffix}.model", dim=DEFAULT_MODEL_CONFIG.fasttext_dim)
    train_glove_cooccurrence(corpus, vocab_path, args.out_dir / f"glove{suffix}_100d.npz", dim=DEFAULT_MODEL_CONFIG.glove_dim)
    sanity_check_neighbours(w2v, ft)


if __name__ == "__main__":
    main()
