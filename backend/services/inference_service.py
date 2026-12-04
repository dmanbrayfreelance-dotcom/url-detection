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

import onnxruntime as ort
from ml_pipeline.config import CHECKPOINTS_DIR, ONNX_DIR
from ml_pipeline.inference.decision import make_url_decision
from ml_pipeline.models.raw_student import MAX_CHAR_LEN, encode_url_batch_chars
from ml_pipeline.models.raw_student_v2 import encode_canonical_batch_chars
from ml_pipeline.training.explainability import TokenExplainabilityEngine
from ml_pipeline.models.student_distiller import DistillationManager
from ..core.db import get_db

class InferenceService:
    def __init__(self):
        self.explainability_engine = TokenExplainabilityEngine()
        # Task 7.6: Require real quantized INT8 ONNX model; fail loudly if missing
        self.distillation_manager = DistillationManager(prefer_int8=True, require_int8=True)
        v2_path = ONNX_DIR / "standalone_student_v2_int8.onnx"
        v1_path = ONNX_DIR / "standalone_student_int8.onnx"
        self.standalone_onnx_path = v2_path if v2_path.exists() else v1_path
        self._standalone_is_v2 = v2_path.exists()
        self._standalone_threshold = 0.49 if v2_path.exists() else 0.50
        self._standalone_session: Optional[ort.InferenceSession] = None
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
        if self.standalone_onnx_path.exists() and self._standalone_session is None:
            self._standalone_session = ort.InferenceSession(
                str(self.standalone_onnx_path), providers=["CPUExecutionProvider"]
            )
        _ = self.explainability_engine.static_embedder
        _ = self.explainability_engine.trans_embedder
        _ = self.explainability_engine.teacher_model
        self.models_warmed_up = True
        return {
            "model_version": self.model_version,
            "teacher_loaded": self.explainability_engine._teacher_model is not None,
            "student_int8_loaded": onnx_path.name == "trackphish_student_int8.onnx",
            "standalone_int8_loaded": self._standalone_session is not None,
            "student_onnx_file": onnx_path.name,
        }

    def get_model_status(self) -> Dict[str, Any]:
        return {
            "model_version": self.model_version,
            "models_warmed_up": self.models_warmed_up,
            "warmup_error": self.warmup_error,
            "teacher_loaded": self.explainability_engine._teacher_model is not None,
            "student_int8_loaded": self.distillation_manager._loaded_path is not None,
            "standalone_int8_loaded": self._standalone_session is not None,
            "student_onnx_file": self.distillation_manager._loaded_path.name if self.distillation_manager._loaded_path else None,
        }

    def _run_standalone_student_scan(self, raw_url: str) -> Dict[str, Any]:
        """Ultra-low-latency (<5 ms E2E) raw-URL INT8 ONNX scan without Transformer/Teacher dependencies."""
        if self._standalone_session is None:
            self._standalone_session = ort.InferenceSession(
                str(self.standalone_onnx_path), providers=["CPUExecutionProvider"]
            )
        eng = self.explainability_engine
        initial_parsed = eng.sanitizer.parse_url(raw_url)
        initial_fh = eng.free_host_analyzer.analyze(raw_url, initial_parsed)
        exp = initial_fh.get("short_url_expansion", {})
        if exp.get("expanded") and exp.get("final_url"):
            inspected_url = exp["final_url"]
            parsed = eng.sanitizer.parse_url(inspected_url)
            fh_res = eng.free_host_analyzer.analyze(inspected_url, parsed, allow_network_expansion=False)
            fh_res["short_url_expansion"] = exp
            fh_res["is_url_shortener"] = initial_fh.get("is_url_shortener", fh_res.get("is_url_shortener"))
            fh_res["matched_shortener"] = initial_fh.get("matched_shortener")
        else:
            inspected_url = raw_url
            parsed = initial_parsed
            fh_res = initial_fh

        token_objects = eng.sanitizer.tokenize_url(inspected_url, remove_stopwords=False, keep_delimiters=True)
        hg_res = eng.homoglyph_guard.analyze(inspected_url)
        lex_res = eng.lexical_analyzer.analyze(inspected_url, parsed)
        char_ids = (
            encode_canonical_batch_chars([inspected_url], max_len=MAX_CHAR_LEN)
            if self._standalone_is_v2
            else encode_url_batch_chars([inspected_url], max_len=MAX_CHAR_LEN)
        )
        aux = np.array([[
            lex_res["lexical_risk_score"],
            hg_res["homoglyph_risk_score"],
            fh_res["free_hosting_risk_score"],
            1.0 if lex_res["is_brand_spoof"] else 0.0,
            1.0 if lex_res["is_ip_host"] else 0.0,
            float(lex_res["shannon_entropy"]["domain"]) / 8.0,
        ]], dtype=np.float32)

        t_m0 = time.perf_counter()
        logits = self._standalone_session.run(None, {"char_ids": char_ids, "aux_features": aux})[0]
        model_latency_ms = round((time.perf_counter() - t_m0) * 1000.0, 2)
        logit = float(logits[0, 0])
        raw_prob = float(1.0 / (1.0 + np.exp(-np.clip(logit, -60.0, 60.0))))

        decision = make_url_decision(
            model_probability=raw_prob,
            homoglyph_res=hg_res,
            free_host_res=fh_res,
            lexical_res=lex_res,
            parsed=parsed,
            threshold=self._standalone_threshold,
            enable_guard_overrides=True,
        )
        tokens_out = []
        for idx, tok_obj in enumerate(token_objects):
            tok_lower = tok_obj["token"].lower()
            is_delim = tok_obj.get("category") == "delimiter"
            reasons = []
            if tok_lower in lex_res.get("spoofed_brands", []):
                reasons.append(f"Targeted brand token spoofing ('{tok_lower}')")
            if any(sub["original"] in tok_lower for sub in hg_res.get("substitutions", [])):
                reasons.append("Confusable homoglyph / mixed-script character")
            if tok_lower in ["signin", "login", "verify", "secure", "banking", "wallet", "account", "recover"]:
                reasons.append(f"High-risk authentication credential keyword ('{tok_lower}')")
            if tok_lower == "@":
                reasons.append("Credential @ delimiter redirection trick")
            if lex_res["is_ip_host"] and tok_obj["category"] == "hostname":
                reasons.append("Direct IP address hostname instead of registered domain")
            w = 0.0 if is_delim else (0.9 if reasons else 0.2)
            tokens_out.append({
                "index": idx,
                "token": tok_obj["token"],
                "category": tok_obj["category"],
                "start": tok_obj["start"],
                "end": tok_obj["end"],
                "attention_weight": w,
                "heat_tier": "critical" if w >= 0.75 else "low",
                "color": "#ef4444" if w >= 0.75 else ("#10b981" if not decision["is_phishing"] else "#6b7280"),
                "rationales": reasons or ["Standalone student raw-URL character signal"],
                "rule_flagged": bool(reasons),
                "rule_severity": "critical" if reasons else None,
                "rule_reasons": reasons,
            })

        indicators = []
        if exp.get("expanded"):
            indicators.append(f"Expanded Short URL -> {inspected_url} ({exp.get('hop_count', 1)} hop(s))")
        if hg_res["is_homoglyph_attack"]:
            indicators.append(f"Homoglyph/IDN Attack Detected: {len(hg_res['substitutions'])} confusable characters")
        if fh_res.get("flag_reason"):
            indicators.append(fh_res["flag_reason"])
        if lex_res["is_brand_spoof"]:
            indicators.append(f"Brand Spoofing: Impersonating {lex_res['spoofed_brands']} on unauthorized domain")
        if lex_res["is_ip_host"]:
            indicators.append("Host Obfuscation: Uses raw IP address as domain")
        if lex_res["has_at_symbol"]:
            indicators.append("Redirection Deception: Contains '@' userinfo credential redirect")

        return {
            "url": raw_url,
            "inspected_url": inspected_url,
            "is_phishing": decision["is_phishing"],
            "verdict": decision["verdict"],
            "model_probability": decision["model_probability"],
            "phishing_probability": decision["phishing_probability"],
            "verdict_source": decision["verdict_source"],
            "override_reason": decision["override_reason"],
            "threat_level": decision["threat_level"],
            "model_mode": "onnx_student",
            "model_latency_ms": model_latency_ms,
            "tokens": tokens_out,
            "threat_indicators": indicators,
            "parsed_structure": parsed,
            "homoglyph_analysis": hg_res,
            "free_host_analysis": fh_res,
            "lexical_analysis": lex_res,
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

        # Fast-path: Standalone Raw-URL INT8 ONNX (<5 ms E2E, zero Transformer extraction overhead)
        use_standalone = (
            mode == "onnx_student"
            and self.standalone_onnx_path.exists()
            and self.distillation_manager.onnx_dir.resolve() == ONNX_DIR.resolve()
        )
        if use_standalone:
            explanation = self._run_standalone_student_scan(raw_url)
        else:
            # Full multi-embedding Teacher Attention extraction + unified guards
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
