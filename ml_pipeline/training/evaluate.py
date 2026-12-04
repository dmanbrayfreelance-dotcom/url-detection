"""
Honest Test-Split Evaluation Pipeline for TrackPhish Enhanced.

Evaluates purely on the held-out test split (`data/processed/test.csv`, 3,000 URLs)
using raw model outputs ONLY (no rule overrides) at decision threshold 0.5:
  1. Simple Baseline: TF-IDF Char N-grams (3-5) + Logistic Regression (fitted on train.csv)
  2. TrackPhish Teacher (Paper Variant, aux_dim=0) -> trackphish_teacher_paper.pt
  3. TrackPhish Teacher (Enhanced Variant, aux_dim=6) -> trackphish_teacher_enhanced.pt

Computes Accuracy, Precision, Recall, F1, FPR, ROC-AUC, and Confusion Matrix,
and saves:
  - ml_pipeline/artifacts/reports/metrics.json
  - ml_pipeline/artifacts/reports/confusion_matrix.png
  - ml_pipeline/artifacts/reports/roc_curve.png
  - ml_pipeline/artifacts/checkpoints/model_metadata.json (regenerated from real runs)
"""
import argparse
import csv
import json
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score, roc_curve
from torch.utils.data import DataLoader

from ..config import ARTIFACTS_DIR, CHECKPOINTS_DIR, DATA_DIR, DEFAULT_MODEL_CONFIG
from ..embeddings.static_embeddings import StaticEmbeddingExtractor
from ..embeddings.transformer_embeddings import ContextualTransformerExtractor
from ..inference.decision import make_url_decision
from ..models.trackphish_1dcnn import TrackPhish1DCNN, load_teacher_checkpoint
from ..preprocessing.free_host_analyzer import FreeHostAnalyzer
from ..preprocessing.homoglyph_guard import HomoglyphGuard
from ..preprocessing.lexical_entropy import LexicalEntropyAnalyzer
from ..preprocessing.url_sanitizer import URLSanitizer
from .train import TrackPhishDataset, load_urls_and_labels

PROCESSED_DIR = DATA_DIR / "processed"
REPORTS_DIR = ARTIFACTS_DIR / "reports"
SEED = 42


def compute_classification_metrics(
    y_true: np.ndarray,
    y_scores: np.ndarray,
    y_pred: Optional[np.ndarray] = None,
    threshold: float = 0.5,
) -> Dict:
    """Computes binary classification metrics at threshold=0.5 (1 = phishing, 0 = legitimate)."""
    y_true_int = y_true.astype(int)
    if y_pred is None:
        y_pred_int = (y_scores >= threshold).astype(int)
    else:
        y_pred_int = y_pred.astype(int)

    tp = int(np.sum((y_pred_int == 1) & (y_true_int == 1)))
    tn = int(np.sum((y_pred_int == 0) & (y_true_int == 0)))
    fp = int(np.sum((y_pred_int == 1) & (y_true_int == 0)))
    fn = int(np.sum((y_pred_int == 0) & (y_true_int == 1)))

    total = len(y_true_int)
    accuracy = (tp + tn) / total if total > 0 else 0.0
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0
    fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
    roc_auc = float(roc_auc_score(y_true_int, y_scores))

    return {
        "total_samples": total,
        "threshold": threshold,
        "accuracy": round(accuracy, 4),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1_score": round(f1, 4),
        "false_positive_rate": round(fpr, 4),
        "roc_auc": round(roc_auc, 4),
        "confusion_matrix": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
    }


def predict_teacher_on_dataset(
    model: TrackPhish1DCNN,
    dataset: TrackPhishDataset,
    use_aux: bool,
    batch_size: int = 64,
    device: str = "cpu",
) -> Tuple[np.ndarray, float]:
    """Runs model-only evaluation over a dataset split without rule overrides."""
    model.eval()
    loader = DataLoader(dataset, batch_size=batch_size, shuffle=False, num_workers=0)
    probs: List[np.ndarray] = []
    t0 = time.perf_counter()
    with torch.no_grad():
        for x, aux, _ in loader:
            x = x.to(device)
            aux_in = aux.to(device) if use_aux else None
            logits, _ = model(x, aux_in)
            p = torch.sigmoid(logits).squeeze(-1).cpu().numpy()
            probs.append(p)
    elapsed_sec = time.perf_counter() - t0
    return np.concatenate(probs, axis=0), elapsed_sec


def train_and_eval_tfidf_baseline(
    train_urls: List[str],
    train_labels: np.ndarray,
    test_urls: List[str],
    test_labels: np.ndarray,
) -> Tuple[Dict, np.ndarray]:
    """Fits TF-IDF char n-grams (3-5) + Logistic Regression strictly on train.csv and evaluates on test.csv."""
    t0 = time.perf_counter()
    vectorizer = TfidfVectorizer(
        analyzer="char_wb",
        ngram_range=(3, 5),
        max_features=30000,
        lowercase=True,
        sublinear_tf=True,
    )
    X_train = vectorizer.fit_transform(train_urls)
    X_test = vectorizer.transform(test_urls)

    clf = LogisticRegression(
        max_iter=1000,
        class_weight="balanced",
        random_state=SEED,
        C=1.0,
    )
    clf.fit(X_train, train_labels.astype(int))
    test_scores = clf.predict_proba(X_test)[:, 1]
    elapsed = round(time.perf_counter() - t0, 2)

    metrics = compute_classification_metrics(test_labels, test_scores, threshold=0.5)
    metrics["train_and_eval_sec"] = elapsed
    return metrics, test_scores


def evaluate_teacher_with_guards(
    test_urls: List[str],
    test_labels: np.ndarray,
    model_scores: np.ndarray,
    threshold: float = 0.5,
) -> Tuple[Dict, np.ndarray]:
    """
    Evaluates Enhanced Teacher probabilities combined with unified Phase 6 rule guards
    (`make_url_decision`), with live short-URL expansion strictly disabled offline.
    """
    t0 = time.perf_counter()
    sanitizer = URLSanitizer()
    hg = HomoglyphGuard()
    fh = FreeHostAnalyzer(enable_short_url_expansion=False)
    lex = LexicalEntropyAnalyzer()

    final_scores = np.zeros(len(test_urls), dtype=np.float32)
    final_preds = np.zeros(len(test_urls), dtype=int)
    override_count = 0
    override_to_phishing = 0
    override_to_legit = 0

    for idx, (url, raw_p) in enumerate(zip(test_urls, model_scores)):
        parsed = sanitizer.parse_url(url)
        hg_res = hg.analyze(url)
        fh_res = fh.analyze(url, parsed, allow_network_expansion=False)
        lex_res = lex.analyze(url, parsed)
        dec = make_url_decision(
            model_probability=float(raw_p),
            homoglyph_res=hg_res,
            free_host_res=fh_res,
            lexical_res=lex_res,
            parsed=parsed,
            threshold=threshold,
            enable_guard_overrides=True,
        )
        final_scores[idx] = dec["phishing_probability"]
        final_preds[idx] = 1 if dec["is_phishing"] else 0
        if dec["verdict_source"] == "guard_override":
            override_count += 1
            if dec["is_phishing"]:
                override_to_phishing += 1
            else:
                override_to_legit += 1

    elapsed = round(time.perf_counter() - t0, 2)
    metrics = compute_classification_metrics(
        test_labels, final_scores, y_pred=final_preds, threshold=threshold
    )
    metrics["guard_eval_sec"] = elapsed
    metrics["rule_override_applied"] = True
    metrics["guard_override_count"] = override_count
    metrics["guard_override_to_phishing"] = override_to_phishing
    metrics["guard_override_to_legit"] = override_to_legit
    return metrics, final_scores


def plot_confusion_matrices(results: Dict[str, Dict], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    names = list(results.keys())
    fig, axes = plt.subplots(1, len(names), figsize=(4.5 * len(names), 4.0))
    if len(names) == 1:
        axes = [axes]

    for ax, name in zip(axes, names):
        cm = results[name]["confusion_matrix"]
        mat = np.array([[cm["tn"], cm["fp"]], [cm["fn"], cm["tp"]]], dtype=int)
        im = ax.imshow(mat, cmap="Blues")
        ax.set_title(f"{name}\nAcc={results[name]['accuracy']*100:.2f}% | F1={results[name]['f1_score']*100:.2f}%")
        ax.set_xticks([0, 1])
        ax.set_xticklabels(["Legit (0)", "Phish (1)"])
        ax.set_yticks([0, 1])
        ax.set_yticklabels(["Legit (0)", "Phish (1)"])
        ax.set_xlabel("Predicted")
        ax.set_ylabel("Actual")
        thresh = mat.max() / 2.0
        for i in range(2):
            for j in range(2):
                ax.text(
                    j, i, f"{mat[i, j]:,}",
                    ha="center", va="center",
                    color="white" if mat[i, j] > thresh else "black",
                    fontsize=11, fontweight="bold",
                )
        fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)

    plt.tight_layout()
    plt.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_roc_curves(
    y_true: np.ndarray,
    curves: Dict[str, Tuple[np.ndarray, float]],
    out_path: Path,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(6.5, 5.2))
    for label, (scores, auc_val) in curves.items():
        fpr_arr, tpr_arr, _ = roc_curve(y_true.astype(int), scores)
        ax.plot(fpr_arr, tpr_arr, lw=2.0, label=f"{label} (AUC = {auc_val:.4f})")

    ax.plot([0, 1], [0, 1], "k--", lw=1.0, alpha=0.6, label="Random (AUC = 0.5000)")
    ax.set_xlabel("False Positive Rate (FPR)")
    ax.set_ylabel("True Positive Rate (Recall)")
    ax.set_title("ROC Curves — Held-Out Test Split (n=3,000)")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="lower right")
    plt.tight_layout()
    plt.savefig(out_path, dpi=150)
    plt.close(fig)


def regenerate_model_metadata(metrics_payload: Dict) -> None:
    """Regenerates model_metadata.json strictly from real training and test evaluation outputs."""
    hist_path = REPORTS_DIR / "training_history.json"
    hist = json.loads(hist_path.read_text(encoding="utf-8")) if hist_path.exists() else {}

    paper_m = metrics_payload["models"]["trackphish_teacher_paper"]
    enh_m = metrics_payload["models"]["trackphish_teacher_enhanced"]

    bench_path = REPORTS_DIR / "distillation_benchmark.json"
    student_metrics = None
    student_note = "Pending Phase 7 Knowledge Distillation & ONNX INT8 export"
    checkpoints = {
        "paper": "trackphish_teacher_paper.pt",
        "enhanced": "trackphish_teacher_enhanced.pt",
    }
    if bench_path.exists():
        bench = json.loads(bench_path.read_text(encoding="utf-8"))
        variants = bench.get("variants", {})
        if {"student_pytorch", "student_onnx_fp32", "student_onnx_int8"}.issubset(variants.keys()):
            student_metrics = {
                "student_pytorch": variants["student_pytorch"]["test_metrics"],
                "student_onnx_fp32": variants["student_onnx_fp32"]["test_metrics"],
                "student_onnx_int8": variants["student_onnx_int8"]["test_metrics"],
                "parity_check_100_urls": bench.get("parity_check_100_urls"),
                "sizes_mb": {k: variants[k]["size_mb"] for k in variants},
                "model_only_latency_ms": {
                    k: {"avg": variants[k]["model_only_latency"]["avg_ms"], "p95": variants[k]["model_only_latency"]["p95_ms"]}
                    for k in variants
                },
                "end_to_end_latency_ms": bench.get("end_to_end_pipeline", {}).get("models_e2e_ms"),
            }
            student_note = "Phase 7 distilled student & INT8 ONNX evaluated on held-out test.csv (n=3,000, model-only)"
            checkpoints["student_pytorch"] = "trackphish_student.pt"
            checkpoints["student_onnx_fp32"] = "../onnx/trackphish_student.onnx"
            checkpoints["student_onnx_int8"] = "../onnx/trackphish_student_int8.onnx"

    metadata = {
        "version": "2.0.0",
        "paper_reference": "IEEE TIFS 2025: TrackPhish (DOI: 10.1109/TIFS.2025.3629558)",
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "dataset": {
            "source": "UCI PhiUSIIL Phishing URL Dataset (stratified 30,000-URL subset)",
            "train_samples": 24000,
            "val_samples": 3000,
            "test_samples": metrics_payload["test_samples"],
            "seed": SEED,
        },
        "training_duration_seconds": hist.get("total_training_sec"),
        "hyperparameters": DEFAULT_MODEL_CONFIG.model_dump(),
        "paper_variant_test_metrics": paper_m,
        "enhanced_variant_test_metrics": enh_m,
        "enhanced_with_guards_test_metrics": metrics_payload["models"].get("trackphish_teacher_enhanced_with_guards"),
        "baseline_tfidf_lr_test_metrics": metrics_payload["models"]["baseline_tfidf_lr"],
        "student_metrics": student_metrics,
        "student_note": student_note,
        "checkpoints": checkpoints,
    }
    meta_path = CHECKPOINTS_DIR / "model_metadata.json"
    meta_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(f"Regenerated metadata from real runs -> {meta_path}")


def run_evaluation(batch_size: int = 64) -> Dict:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    device = "cuda" if torch.cuda.is_available() else "cpu"

    print("=== Honest Test-Split Evaluation (data/processed/test.csv, threshold=0.5, no rule overrides) ===")
    train_urls, train_labels = load_urls_and_labels("train")
    test_urls, test_labels = load_urls_and_labels("test")

    # 1. Baseline: TF-IDF Char N-grams + Logistic Regression
    print("--> Training & evaluating baseline (TF-IDF Char N-grams 3-5 + Logistic Regression)...")
    base_metrics, base_scores = train_and_eval_tfidf_baseline(train_urls, train_labels, test_urls, test_labels)
    print(f"    [Baseline TF-IDF+LR] Acc={base_metrics['accuracy']*100:.2f}% | Prec={base_metrics['precision']*100:.2f}% | Rec={base_metrics['recall']*100:.2f}% | F1={base_metrics['f1_score']*100:.2f}% | FPR={base_metrics['false_positive_rate']*100:.2f}% | AUC={base_metrics['roc_auc']:.4f}")

    # Load test embedding datasets once per track (paper=428d, enhanced=476d)
    test_ds_paper = TrackPhishDataset("test", mode="paper")
    test_ds_enh = TrackPhishDataset("test", mode="enhanced")
    ext_urls, ext_labels = load_urls_and_labels("external_benchmark")
    ext_ds_paper = TrackPhishDataset("external_benchmark", mode="paper")
    ext_ds_enh = TrackPhishDataset("external_benchmark", mode="enhanced")

    # 2. Paper Teacher Variant (428d, aux_dim=0)
    print("--> Evaluating TrackPhish Paper Teacher (428d, aux_dim=0, model-only)...")
    paper_model = load_teacher_checkpoint(CHECKPOINTS_DIR / "trackphish_teacher_paper.pt", device=device)
    paper_scores, paper_sec = predict_teacher_on_dataset(paper_model, test_ds_paper, use_aux=False, batch_size=batch_size, device=device)
    paper_metrics = compute_classification_metrics(test_labels, paper_scores, threshold=0.5)
    paper_metrics["test_eval_sec"] = round(paper_sec, 2)
    print(f"    [Paper Teacher]      Acc={paper_metrics['accuracy']*100:.2f}% | Prec={paper_metrics['precision']*100:.2f}% | Rec={paper_metrics['recall']*100:.2f}% | F1={paper_metrics['f1_score']*100:.2f}% | FPR={paper_metrics['false_positive_rate']*100:.2f}% | AUC={paper_metrics['roc_auc']:.4f}")

    # 3. Enhanced Teacher Variant (476d with XLM-R + delimiter-preserving tokens + aux_dim=6)
    print("--> Evaluating TrackPhish Enhanced Teacher (476d, aux_dim=6, model-only)...")
    enh_model = load_teacher_checkpoint(CHECKPOINTS_DIR / "trackphish_teacher_enhanced.pt", device=device)
    enh_scores, enh_sec = predict_teacher_on_dataset(enh_model, test_ds_enh, use_aux=True, batch_size=batch_size, device=device)
    enh_metrics = compute_classification_metrics(test_labels, enh_scores, threshold=0.5)
    enh_metrics["test_eval_sec"] = round(enh_sec, 2)
    print(f"    [Enhanced Teacher]   Acc={enh_metrics['accuracy']*100:.2f}% | Prec={enh_metrics['precision']*100:.2f}% | Rec={enh_metrics['recall']*100:.2f}% | F1={enh_metrics['f1_score']*100:.2f}% | FPR={enh_metrics['false_positive_rate']*100:.2f}% | AUC={enh_metrics['roc_auc']:.4f}")

    # External Benchmark evaluation (n=3,739 zero-overlap external URLs)
    ext_base_metrics, _ = train_and_eval_tfidf_baseline(train_urls, train_labels, ext_urls, ext_labels)
    ext_paper_scores, _ = predict_teacher_on_dataset(paper_model, ext_ds_paper, use_aux=False, batch_size=batch_size, device=device)
    ext_enh_scores, _ = predict_teacher_on_dataset(enh_model, ext_ds_enh, use_aux=True, batch_size=batch_size, device=device)
    ext_guard_metrics, _ = evaluate_teacher_with_guards(ext_urls, ext_labels, ext_enh_scores, threshold=0.5)
    external_summary = {
        "split": "data/processed/external_benchmark.csv",
        "samples": len(ext_labels),
        "baseline_tfidf_lr": ext_base_metrics,
        "trackphish_teacher_paper": compute_classification_metrics(ext_labels, ext_paper_scores, threshold=0.5),
        "trackphish_teacher_enhanced": compute_classification_metrics(ext_labels, ext_enh_scores, threshold=0.5),
        "trackphish_teacher_enhanced_with_guards": ext_guard_metrics,
    }

    # 4. Enhanced Teacher + Phase 6 Security Guards (unified make_url_decision, offline guards only)
    print("--> Evaluating TrackPhish Enhanced Teacher + Rule Guards (make_url_decision, offline)...")
    guard_metrics, guard_scores = evaluate_teacher_with_guards(test_urls, test_labels, enh_scores, threshold=0.5)
    print(
        f"    [Enhanced + Guards]  Acc={guard_metrics['accuracy']*100:.2f}% | Prec={guard_metrics['precision']*100:.2f}% | "
        f"Rec={guard_metrics['recall']*100:.2f}% | F1={guard_metrics['f1_score']*100:.2f}% | "
        f"FPR={guard_metrics['false_positive_rate']*100:.2f}% | AUC={guard_metrics['roc_auc']:.4f} | "
        f"Overrides={guard_metrics['guard_override_count']} "
        f"(+phish={guard_metrics['guard_override_to_phishing']}, +legit={guard_metrics['guard_override_to_legit']})"
    )

    models_summary = {
        "baseline_tfidf_lr": base_metrics,
        "trackphish_teacher_paper": paper_metrics,
        "trackphish_teacher_enhanced": enh_metrics,
        "trackphish_teacher_enhanced_with_guards": guard_metrics,
    }
    payload = {
        "evaluation_date": time.strftime("%Y-%m-%d %H:%M:%S"),
        "split": "data/processed/test.csv",
        "test_samples": len(test_labels),
        "test_legit": int((test_labels == 0).sum()),
        "test_phish": int((test_labels == 1).sum()),
        "rule_override_applied": False,
        "with_guards_comparison_included": True,
        "threshold": 0.5,
        "models": models_summary,
        "external_benchmark": external_summary,
        "ieee_paper_reported": {
            "source": "Kondaiah et al., IEEE TIFS 2025 (121,966 URLs, 80/20 split)",
            "accuracy": 0.9541,
            "recall": 0.9488,
            "f1_score": 0.9310,
            "false_positive_rate": 0.0144,
            "benchmark_d1_accuracy": 0.9855,
        },
    }

    metrics_path = REPORTS_DIR / "metrics.json"
    metrics_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved test metrics -> {metrics_path}")

    cm_path = REPORTS_DIR / "confusion_matrix.png"
    plot_confusion_matrices(
        {
            "Baseline (TF-IDF+LR)": base_metrics,
            "TrackPhish Paper": paper_metrics,
            "TrackPhish Enhanced": enh_metrics,
            "Enhanced + Guards": guard_metrics,
        },
        cm_path,
    )
    print(f"Saved confusion matrices -> {cm_path}")

    roc_path = REPORTS_DIR / "roc_curve.png"
    plot_roc_curves(
        test_labels,
        {
            "Baseline (TF-IDF+LR)": (base_scores, base_metrics["roc_auc"]),
            "TrackPhish Paper": (paper_scores, paper_metrics["roc_auc"]),
            "TrackPhish Enhanced": (enh_scores, enh_metrics["roc_auc"]),
            "Enhanced + Guards": (guard_scores, guard_metrics["roc_auc"]),
        },
        roc_path,
    )
    print(f"Saved ROC curve -> {roc_path}")

    regenerate_model_metadata(payload)
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate trained TrackPhish models on held-out test split.")
    parser.add_argument("--batch-size", type=int, default=64)
    args = parser.parse_args()
    run_evaluation(batch_size=args.batch_size)


if __name__ == "__main__":
    main()
