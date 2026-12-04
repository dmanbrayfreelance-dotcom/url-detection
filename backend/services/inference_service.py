"""
Inference Service for TrackPhish Enhanced.
Coordinates Teacher (Attention + Explainability Heatmap) and ONNX Student (Ultra-low latency)
inference modes, integrates algorithmic risk guards, and records scan events into MongoDB Atlas.
"""
import json
import time
import uuid
import numpy as np
from datetime import datetime, timezone
from typing import Dict, Any, Optional

from ml_pipeline.config import CHECKPOINTS_DIR
from ml_pipeline.inference.decision import make_url_decision
from ml_pipeline.training.explainability import TokenExplainabilityEngine
from ml_pipeline.models.student_distiller import DistillationManager
from ..core.db import get_db

class InferenceService:
    def __init__(self):
        self.explainability_engine = TokenExplainabilityEngine()
        # Task 7.6: Require real quantized INT8 ONNX model; fail loudly if missing
        self.distillation_manager = DistillationManager(prefer_int8=True, require_int8=True)
        self.db = get_db()
        self.model_version = self._load_model_version()
        self.models_warmed_up = False
        self.warmup_error: Optional[str] = None

    def _load_model_version(self) -> str:
        meta_path = CHECKPOINTS_DIR / "model_metadata.json"
        if meta_path.exists():
            try:
                return str(json.loads(meta_path.read_text(encoding="utf-8")).get("version", "2.0.0"))
            except Exception:
                return "2.0.0"
        return "2.0.0"

    def warmup_models(self) -> Dict[str, Any]:
        """Task 8.1: Eagerly loads trained PyTorch Teacher and quantized INT8 ONNX Student once at startup."""
        self.warmup_error = None
        onnx_path = self.distillation_manager.ensure_ready()
        _ = self.explainability_engine.static_embedder
        _ = self.explainability_engine.trans_embedder
        _ = self.explainability_engine.teacher_model
        self.models_warmed_up = True
        return {
            "model_version": self.model_version,
            "teacher_loaded": self.explainability_engine._teacher_model is not None,
            "student_int8_loaded": onnx_path.name == "trackphish_student_int8.onnx",
            "student_onnx_file": onnx_path.name,
        }

    def get_model_status(self) -> Dict[str, Any]:
        return {
            "model_version": self.model_version,
            "models_warmed_up": self.models_warmed_up,
            "warmup_error": self.warmup_error,
            "teacher_loaded": self.explainability_engine._teacher_model is not None,
            "student_int8_loaded": self.distillation_manager._loaded_path is not None,
            "student_onnx_file": self.distillation_manager._loaded_path.name if self.distillation_manager._loaded_path else None,
        }

    def scan_url(self, raw_url: str, mode: str = "teacher_attention") -> Dict[str, Any]:
        """
        Scans a raw URL using the selected inference mode without live page fetching.
        Persists results into MongoDB Atlas `scan_logs` collection.
        """
        scan_id = str(uuid.uuid4())
        start_time = time.perf_counter()

        if mode == "onnx_student":
            # Fail immediately if trackphish_student_int8.onnx is missing (no fallback)
            self.distillation_manager.ensure_ready()

        # Step 1: Feature extraction, guards, and token attention explanation
        explanation = self.explainability_engine.explain_url(
            raw_url, return_model_inputs=(mode == "onnx_student")
        )

        if mode == "onnx_student":
            comb, aux = explanation.pop("_model_inputs")
            parsed = explanation["parsed_structure"]
            lex = explanation["lexical_analysis"]
            hg = explanation["homoglyph_analysis"]
            fh = explanation["free_host_analysis"]

            student_prob, student_model_ms = self.distillation_manager.run_student_inference(comb, aux)
            decision = make_url_decision(
                model_probability=student_prob,
                homoglyph_res=hg,
                free_host_res=fh,
                lexical_res=lex,
                parsed=parsed,
                threshold=0.5,
                enable_guard_overrides=True,
            )

            explanation["model_probability"] = decision["model_probability"]
            explanation["phishing_probability"] = decision["phishing_probability"]
            explanation["is_phishing"] = decision["is_phishing"]
            explanation["verdict"] = decision["verdict"]
            explanation["verdict_source"] = decision["verdict_source"]
            explanation["override_reason"] = decision["override_reason"]
            explanation["threat_level"] = decision["threat_level"]
            explanation["model_mode"] = "onnx_student"
            explanation["model_latency_ms"] = student_model_ms

        elapsed_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
        model_latency_ms = round(float(explanation.get("model_latency_ms", 0.0)), 2)
        created_timestamp = datetime.now(timezone.utc).isoformat()

        # Format tokens array with pure trained attention weight + separate rule overlay flags (Task 8.4)
        formatted_tokens = []
        for t in explanation["tokens"]:
            formatted_tokens.append({
                "token": t["token"],
                "weight": t["attention_weight"],
                "attention_weight": t["attention_weight"],
                "risk_tag": t["heat_tier"],
                "start": t.get("start"),
                "end": t.get("end"),
                "category": t.get("category"),
                "color": t.get("color"),
                "rationales": t.get("rationales", []),
                "rule_flagged": bool(t.get("rule_flagged", False)),
                "rule_severity": t.get("rule_severity"),
                "rule_reasons": t.get("rule_reasons", []),
            })

        # Normalized URL (lowercase hostname, normalized confusables)
        normalized_url = explanation.get("homoglyph_analysis", {}).get("normalized_ascii", raw_url)
        verdict = "phishing" if explanation["is_phishing"] else "legitimate"
        confidence = explanation["phishing_probability"] if verdict == "phishing" else round(1.0 - explanation["phishing_probability"], 4)

        guards_payload = {
            "free_host_guard": explanation["free_host_analysis"],
            "homoglyph_guard": explanation["homoglyph_analysis"],
            "lexical_entropy": explanation["lexical_analysis"]
        }

        # Full MongoDB Atlas `scan_logs` document
        scan_doc = {
            "id": scan_id,
            "scan_id": scan_id,
            "url": raw_url,
            "normalized_url": normalized_url,
            "verdict": verdict,
            "confidence": confidence,
            "risk_score": explanation["phishing_probability"],
            "model_mode": mode,
            "model_version": self.model_version,
            "latency_ms": elapsed_ms,
            "model_latency_ms": model_latency_ms,
            "tokens": formatted_tokens,
            "guards": guards_payload,
            "threat_indicators": explanation["threat_indicators"],
            "created_at": created_timestamp,

            # Backward-compatible convenience fields for frontend / extension
            "inspected_url": explanation.get("inspected_url", raw_url),
            "model_probability": explanation.get("model_probability", explanation["phishing_probability"]),
            "verdict_source": explanation.get("verdict_source", "model"),
            "override_reason": explanation.get("override_reason"),
            "is_phishing": explanation["is_phishing"],
            "phishing_probability": explanation["phishing_probability"],
            "threat_level": explanation["threat_level"],
            "inference_mode": mode,
            "inference_latency_ms": elapsed_ms,
            "homoglyph_analysis": explanation["homoglyph_analysis"],
            "free_host_analysis": explanation["free_host_analysis"],
            "lexical_analysis": explanation["lexical_analysis"],
            "timestamp": created_timestamp
        }

        # Persist to MongoDB Atlas / fallback
        self.db.insert_scan_log(scan_doc)
        return scan_doc

# Singleton instance
inference_service = InferenceService()
