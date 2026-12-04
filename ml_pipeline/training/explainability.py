"""
Explainability Module: Token Attention Weight Extractor and Rationale Generator.
Extracts token-level attention weights from the Scaled Dot-Product Fusion Attention layer,
maps them to character spans, assigns color heat tiers, and generates human-interpretable
cybersecurity rationales for security analysts.
"""
from typing import List, Dict, Any, Optional
from pathlib import Path
import time
import numpy as np

from ..config import CHECKPOINTS_DIR
from ..inference.decision import make_url_decision
from ..preprocessing.url_sanitizer import URLSanitizer
from ..preprocessing.homoglyph_guard import HomoglyphGuard
from ..preprocessing.free_host_analyzer import FreeHostAnalyzer
from ..preprocessing.lexical_entropy import LexicalEntropyAnalyzer
from ..embeddings.static_embeddings import StaticEmbeddingExtractor
from ..embeddings.transformer_embeddings import ContextualTransformerExtractor
from ..models.trackphish_1dcnn import TrackPhish1DCNN, load_teacher_checkpoint

class TokenExplainabilityEngine:
    def __init__(self, max_seq_len: int = 128, checkpoint_path: Optional[Path] = None):
        self.sanitizer = URLSanitizer(max_sequence_length=max_seq_len)
        self.homoglyph_guard = HomoglyphGuard()
        self.free_host_analyzer = FreeHostAnalyzer()
        self.lexical_analyzer = LexicalEntropyAnalyzer()

        self.max_seq_len = max_seq_len
        self._static_embedder: Optional[StaticEmbeddingExtractor] = None
        self._trans_embedder: Optional[ContextualTransformerExtractor] = None
        self.checkpoint_path = Path(checkpoint_path) if checkpoint_path else (CHECKPOINTS_DIR / "trackphish_teacher_enhanced.pt")
        self._teacher_model: Optional[TrackPhish1DCNN] = None

    @property
    def static_embedder(self) -> StaticEmbeddingExtractor:
        if self._static_embedder is None:
            in_dim = getattr(self._teacher_model, "input_dim", None)
            if in_dim is None and self.checkpoint_path.exists():
                in_dim = getattr(self.teacher_model, "input_dim", 428)
            mode = "enhanced" if in_dim == 476 else "paper"
            self._static_embedder = StaticEmbeddingExtractor(max_seq_len=self.max_seq_len, mode=mode)
        return self._static_embedder

    @static_embedder.setter
    def static_embedder(self, value: StaticEmbeddingExtractor) -> None:
        self._static_embedder = value

    @property
    def trans_embedder(self) -> ContextualTransformerExtractor:
        if self._trans_embedder is None:
            in_dim = getattr(self._teacher_model, "input_dim", None)
            if in_dim is None and self.checkpoint_path.exists():
                in_dim = getattr(self.teacher_model, "input_dim", 428)
            mode = "enhanced" if in_dim == 476 else "paper"
            self._trans_embedder = ContextualTransformerExtractor(max_seq_len=self.max_seq_len, mode=mode)
        return self._trans_embedder

    @trans_embedder.setter
    def trans_embedder(self, value: ContextualTransformerExtractor) -> None:
        self._trans_embedder = value

    @property
    def teacher_model(self) -> TrackPhish1DCNN:
        if self._teacher_model is None:
            self._teacher_model = load_teacher_checkpoint(self.checkpoint_path, device="cpu")
        return self._teacher_model

    def explain_url(self, raw_url: str, return_model_inputs: bool = False) -> Dict[str, Any]:
        """
        Runs full feature extraction, fusion attention, and generates token-level explainability.
        """
        # 1. Initial Parsing & Free-Host/Shortener Analysis (optional safe HEAD expansion)
        initial_parsed = self.sanitizer.parse_url(raw_url)
        initial_free_host_res = self.free_host_analyzer.analyze(raw_url, initial_parsed)
        expansion_info = initial_free_host_res.get("short_url_expansion", {})
        if expansion_info.get("expanded") and expansion_info.get("final_url"):
            inspected_url = expansion_info["final_url"]
            parsed = self.sanitizer.parse_url(inspected_url)
            free_host_res = self.free_host_analyzer.analyze(
                inspected_url,
                parsed,
                allow_network_expansion=False,
            )
            free_host_res["short_url_expansion"] = expansion_info
            free_host_res["is_url_shortener"] = initial_free_host_res.get("is_url_shortener", free_host_res.get("is_url_shortener"))
            free_host_res["matched_shortener"] = initial_free_host_res.get("matched_shortener")
        else:
            inspected_url = raw_url
            parsed = initial_parsed
            free_host_res = initial_free_host_res

        # 2. Tokenization & Lexical / Homoglyph Guards on inspected URL
        token_objects = self.sanitizer.tokenize_url(inspected_url, remove_stopwords=False, keep_delimiters=True)
        in_dim = getattr(self.teacher_model, "input_dim", 428)
        use_enhanced_toks = in_dim == 476
        token_strings = (
            self.sanitizer.get_enhanced_token_strings(inspected_url)
            if use_enhanced_toks
            else self.sanitizer.get_token_strings(inspected_url)
        )
        homoglyph_res = self.homoglyph_guard.analyze(inspected_url)
        lexical_res = self.lexical_analyzer.analyze(inspected_url, parsed)

        # 3. Embedding extraction
        static_seq = self.static_embedder.extract_static_sequence(token_strings)  # [128, 300]
        trans_seq = self.trans_embedder.extract_contextual_sequence(token_strings, raw_url=inspected_url)  # [128, 128 or 176]
        combined_embeddings = np.concatenate([static_seq, trans_seq], axis=-1)

        # 4. Auxiliary feature vector
        aux_features = np.array([
            lexical_res["lexical_risk_score"],
            homoglyph_res["homoglyph_risk_score"],
            free_host_res["free_hosting_risk_score"],
            1.0 if lexical_res["is_brand_spoof"] else 0.0,
            1.0 if lexical_res["is_ip_host"] else 0.0,
            float(lexical_res["shannon_entropy"]["domain"]) / 8.0
        ], dtype=np.float32)

        # 5. Teacher inference & unified decision layer (BUG-5 single source of truth)
        model_t0 = time.perf_counter()
        raw_prob, attention_weights = self.teacher_model.predict_url(combined_embeddings, aux_features)
        model_latency_ms = round((time.perf_counter() - model_t0) * 1000.0, 2)

        decision = make_url_decision(
            model_probability=raw_prob,
            homoglyph_res=homoglyph_res,
            free_host_res=free_host_res,
            lexical_res=lexical_res,
            parsed=parsed,
            threshold=0.5,
            enable_guard_overrides=True,
        )
        final_probability = decision["phishing_probability"]

        # 6. Map raw trained model attention weights from model-input tokens back onto token_objects
        annotated_tokens: List[Dict[str, Any]] = []
        raw_weights = [0.0] * len(token_objects)
        if use_enhanced_toks:
            for i, tok_obj in enumerate(token_objects):
                if i < len(attention_weights) and tok_obj.get("category") != "delimiter":
                    raw_weights[i] = float(attention_weights[i])
        else:
            m_idx = 0
            for i, tok_obj in enumerate(token_objects):
                if (
                    m_idx < len(token_strings)
                    and not tok_obj.get("is_stopword", False)
                    and tok_obj.get("category") != "delimiter"
                    and tok_obj["token"].lower() == token_strings[m_idx].lower()
                ):
                    if m_idx < len(attention_weights):
                        raw_weights[i] = float(attention_weights[m_idx])
                    m_idx += 1
        max_raw_w = max(raw_weights) if raw_weights else 0.0

        for i, tok_obj in enumerate(token_objects):
            raw_w = raw_weights[i]
            tok_text = tok_obj["token"].lower()

            # Normalize relative share solely for visual tier bucketing while keeping exact raw model weight
            rel_w = (raw_w / max_raw_w) if max_raw_w > 0 else 0.0
            if rel_w >= 0.75:
                tier = "critical"
                color_hex = "#ef4444"
            elif rel_w >= 0.50:
                tier = "high"
                color_hex = "#f97316"
            elif rel_w >= 0.25:
                tier = "moderate"
                color_hex = "#eab308"
            else:
                tier = "low"
                color_hex = "#10b981" if final_probability < 0.5 else "#6b7280"

            # Separate rule-highlighted overlay reasons (never mutates raw model attention weight)
            rule_reasons: List[str] = []
            if tok_text in lexical_res.get("spoofed_brands", []):
                rule_reasons.append(f"Targeted brand token spoofing ('{tok_text}')")

            if any(sub["original"] in tok_text for sub in homoglyph_res.get("substitutions", [])):
                rule_reasons.append("Confusable homoglyph / mixed-script character")

            if free_host_res["is_free_hosting"] and tok_text in [free_host_res.get("matched_free_host"), "sites", "docs", "wixsite", "weebly", "webflow"]:
                rule_reasons.append(f"Free hosting infrastructure domain ({tok_text})")

            if free_host_res["is_url_shortener"] and tok_text in [free_host_res.get("matched_shortener"), "bit", "tinyurl"]:
                rule_reasons.append(f"Known URL shortener mask ({tok_text})")

            if tok_text in ["signin", "login", "verify", "secure", "banking", "wallet", "account", "recover"]:
                rule_reasons.append(f"High-risk authentication credential keyword ('{tok_text}')")

            if tok_text == "@":
                rule_reasons.append("Credential @ delimiter redirection trick")

            if lexical_res["is_ip_host"] and tok_obj["category"] == "hostname":
                rule_reasons.append("Direct IP address hostname instead of registered domain")

            rule_severity = "critical" if (tok_text == "@" or any("homoglyph" in r.lower() or "brand" in r.lower() or "ip" in r.lower() for r in rule_reasons)) else ("high" if rule_reasons else None)

            annotated_tokens.append({
                "index": i,
                "token": tok_obj["token"],
                "category": tok_obj["category"],
                "start": tok_obj["start"],
                "end": tok_obj["end"],
                "attention_weight": round(raw_w, 4),
                "heat_tier": tier,
                "color": color_hex,
                "rationales": rule_reasons or [f"Trained attention share: {raw_w:.4f}"],
                "rule_flagged": bool(rule_reasons),
                "rule_severity": rule_severity,
                "rule_reasons": rule_reasons,
            })

        # Key threat indicators list
        threat_indicators = []
        if expansion_info.get("expanded"):
            threat_indicators.append(
                f"Expanded Short URL -> {inspected_url} ({expansion_info.get('hop_count', 1)} hop(s))"
            )
        if homoglyph_res["is_homoglyph_attack"]:
            threat_indicators.append(f"Homoglyph/IDN Attack Detected: {len(homoglyph_res['substitutions'])} confusable characters (Script: {', '.join(homoglyph_res['detected_scripts'])})")
        if free_host_res["flag_reason"]:
            threat_indicators.append(free_host_res["flag_reason"])
        if lexical_res["is_brand_spoof"]:
            threat_indicators.append(f"Brand Spoofing: Impersonating {lexical_res['spoofed_brands']} on unauthorized domain")
        if lexical_res["is_ip_host"]:
            threat_indicators.append("Host Obfuscation: Uses raw IP address as domain")
        if lexical_res["has_at_symbol"]:
            threat_indicators.append("Redirection Deception: Contains '@' userinfo credential redirect")
        if lexical_res["shannon_entropy"]["domain"] > 4.2:
            threat_indicators.append(f"High Shannon Domain Entropy ({lexical_res['shannon_entropy']['domain']}): indicates algorithmic or generated domain")

        result = {
            "url": raw_url,
            "inspected_url": inspected_url,
            "is_phishing": decision["is_phishing"],
            "verdict": decision["verdict"],
            "model_probability": decision["model_probability"],
            "phishing_probability": decision["phishing_probability"],
            "verdict_source": decision["verdict_source"],
            "override_reason": decision["override_reason"],
            "threat_level": decision["threat_level"],
            "model_mode": "teacher_attention",
            "model_latency_ms": model_latency_ms,
            "tokens": annotated_tokens,
            "threat_indicators": threat_indicators,
            "parsed_structure": parsed,
            "homoglyph_analysis": homoglyph_res,
            "free_host_analysis": free_host_res,
            "lexical_analysis": lexical_res
        }
        if return_model_inputs:
            result["_model_inputs"] = (combined_embeddings, aux_features)
        return result
