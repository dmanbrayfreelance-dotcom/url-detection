"""
Unified URL Classification Decision Module (Fixes BUG-5).

Single source of truth used by:
  - TokenExplainabilityEngine (`ml_pipeline/training/explainability.py`)
  - InferenceService (`backend/services/inference_service.py`)
  - TrackPhish Evaluator (`ml_pipeline/training/evaluate.py`)

The trained neural model probability is always the primary decision.
Rule guards may ONLY apply a documented, explicitly labelled override
(`verdict_source: "model" | "guard_override"`, with `override_reason`).
"""
from typing import Any, Dict, Optional

from ..config import TARGET_BRANDS


def make_url_decision(
    model_probability: float,
    homoglyph_res: Dict[str, Any],
    free_host_res: Dict[str, Any],
    lexical_res: Dict[str, Any],
    parsed: Dict[str, Any],
    threshold: float = 0.5,
    enable_guard_overrides: bool = True,
) -> Dict[str, Any]:
    """
    Combines primary model probability with optional documented security guard overrides.
    Returns:
      - model_probability: raw sigmoid output from trained neural model
      - phishing_probability: final probability after any explicit override
      - is_phishing: boolean decision at threshold
      - verdict: "phishing" | "legitimate"
      - verdict_source: "model" | "guard_override"
      - override_reason: human-readable explanation if overridden, else None
      - threat_level: CRITICAL_PHISHING / SUSPICIOUS_PHISHING / LOW_RISK_BENIGN / SAFE_LEGITIMATE
    """
    raw_prob = float(min(1.0, max(0.0, model_probability)))
    model_is_phish = raw_prob >= threshold

    final_prob = raw_prob
    verdict_source = "model"
    override_reason: Optional[str] = None

    if enable_guard_overrides:
        clean_host = (parsed.get("hostname") or "").lower()
        is_known_legit_brand_host = any(
            clean_host == legit or clean_host == f"www.{legit}"
            for legit_list in TARGET_BRANDS.values()
            for legit in legit_list
        )

        # High-confidence phishing guard checks
        guard_phish_prob: Optional[float] = None
        guard_phish_reason: Optional[str] = None

        if homoglyph_res.get("is_homoglyph_attack"):
            guard_phish_prob = max(raw_prob, 0.92)
            brand = homoglyph_res.get("detected_target_brand")
            guard_phish_reason = (
                f"IDN homoglyph spoofing target brand '{brand}'"
                if brand
                else "IDN homoglyph / mixed-script attack detected"
            )
        elif free_host_res.get("is_free_hosting") and free_host_res.get("free_hosting_risk_score", 0.0) >= 0.85:
            guard_phish_prob = max(raw_prob, 0.90)
            guard_phish_reason = free_host_res.get("flag_reason") or "Abuse on free-hosting platform"
        elif lexical_res.get("is_brand_spoof"):
            guard_phish_prob = max(raw_prob, 0.88)
            guard_phish_reason = f"Brand spoofing detected ({lexical_res.get('spoofed_brands', [])})"
        elif lexical_res.get("is_ip_host"):
            guard_phish_prob = max(raw_prob, 0.86)
            guard_phish_reason = "Raw IP address used as hostname"
        elif lexical_res.get("has_at_symbol"):
            guard_phish_prob = max(raw_prob, 0.85)
            guard_phish_reason = "Credential '@' redirection delimiter in URL"

        if guard_phish_prob is not None:
            final_prob = float(min(1.0, guard_phish_prob))
            if not model_is_phish:
                verdict_source = "guard_override"
                override_reason = guard_phish_reason
        elif (
            is_known_legit_brand_host
            and not free_host_res.get("is_free_hosting")
            and not lexical_res.get("has_at_symbol")
            and not lexical_res.get("is_ip_host")
        ):
            # Authoritative brand domain false-positive safeguard
            if model_is_phish:
                final_prob = min(raw_prob, 0.15)
                verdict_source = "guard_override"
                override_reason = f"Verified authoritative brand host ({clean_host})"

    is_phishing = final_prob >= threshold
    verdict = "phishing" if is_phishing else "legitimate"
    threat_level = (
        "CRITICAL_PHISHING" if final_prob >= 0.85
        else "SUSPICIOUS_PHISHING" if final_prob >= 0.50
        else "LOW_RISK_BENIGN" if final_prob >= 0.20
        else "SAFE_LEGITIMATE"
    )

    return {
        "model_probability": round(raw_prob, 4),
        "phishing_probability": round(final_prob, 4),
        "is_phishing": is_phishing,
        "verdict": verdict,
        "verdict_source": verdict_source,
        "override_reason": override_reason,
        "threat_level": threat_level,
    }
