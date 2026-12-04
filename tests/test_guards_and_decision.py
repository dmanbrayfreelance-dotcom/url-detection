"""
Phase 6 Verification Tests:
  - Task 6.1: Unified decision engine (`make_url_decision`), explainability & inference service alignment
  - Task 6.2: SSRF-safe HEAD-only short-URL expansion (mocked HTTP & DNS; no live phishing requests)
  - Task 6.3: Path-aware free-hosting abuse detection vs benign pages & token-boundary brand matching
  - Task 6.4: Optional `xlm-roberta-base` hook for IDN/non-ASCII URLs (mocked encoder)
  - Task 6.5: Internationalized / Unicode homoglyph & Punycode guard tests (Cyrillic, Arabic, CJK)
"""
from types import SimpleNamespace
import inspect
import socket
import sys
from pathlib import Path

import httpx
import numpy as np
import torch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from ml_pipeline.embeddings.transformer_embeddings import (
    ContextualTransformerExtractor,
    has_idn_or_non_ascii,
)
from ml_pipeline.inference.decision import make_url_decision
from ml_pipeline.preprocessing.free_host_analyzer import FreeHostAnalyzer
from ml_pipeline.preprocessing.homoglyph_guard import HomoglyphGuard
from ml_pipeline.preprocessing.lexical_entropy import LexicalEntropyAnalyzer
from ml_pipeline.preprocessing.url_sanitizer import URLSanitizer
from ml_pipeline.training import explainability as explainability_mod


# ---------------------------------------------------------------------------
# Task 6.1: Unified Decision Engine
# ---------------------------------------------------------------------------

def test_make_url_decision_model_vs_guard_override():
    sanitizer = URLSanitizer()
    hg = HomoglyphGuard()
    fh = FreeHostAnalyzer(enable_short_url_expansion=False)
    lex = LexicalEntropyAnalyzer()

    # 1. Neutral domain where no guard fires -> purely model verdict
    neutral_url = "https://example-shop-portal.org/catalog/item-42"
    p_neutral = sanitizer.parse_url(neutral_url)
    d_model = make_url_decision(
        model_probability=0.82,
        homoglyph_res=hg.analyze(neutral_url),
        free_host_res=fh.analyze(neutral_url, p_neutral),
        lexical_res=lex.analyze(neutral_url, p_neutral),
        parsed=p_neutral,
        enable_guard_overrides=True,
    )
    assert d_model["is_phishing"] is True
    assert d_model["verdict"] == "phishing"
    assert d_model["verdict_source"] == "model"
    assert d_model["override_reason"] is None
    assert d_model["model_probability"] == 0.82
    assert d_model["phishing_probability"] == 0.82

    # 2. Low neural score overridden by Homoglyph phishing guard -> guard_override
    homo_url = "https://p\u0430ypal.com/signin"  # Cyrillic small letter a
    p_homo = sanitizer.parse_url(homo_url)
    d_homo = make_url_decision(
        model_probability=0.14,
        homoglyph_res=hg.analyze(homo_url),
        free_host_res=fh.analyze(homo_url, p_homo),
        lexical_res=lex.analyze(homo_url, p_homo),
        parsed=p_homo,
        enable_guard_overrides=True,
    )
    assert d_homo["is_phishing"] is True
    assert d_homo["verdict_source"] == "guard_override"
    assert d_homo["override_reason"] is not None
    assert "paypal" in d_homo["override_reason"].lower()
    assert d_homo["model_probability"] == 0.14
    assert d_homo["phishing_probability"] >= 0.90

    # 3. Model already says phishing + guard agrees -> verdict_source remains "model"
    d_agree = make_url_decision(
        model_probability=0.96,
        homoglyph_res=hg.analyze(homo_url),
        free_host_res=fh.analyze(homo_url, p_homo),
        lexical_res=lex.analyze(homo_url, p_homo),
        parsed=p_homo,
        enable_guard_overrides=True,
    )
    assert d_agree["is_phishing"] is True
    assert d_agree["verdict_source"] == "model"
    assert d_agree["override_reason"] is None

    # 4. Authoritative legit brand host false-positive safeguard -> guard_override to legitimate
    legit_url = "https://www.paypal.com/us/home"
    p_legit = sanitizer.parse_url(legit_url)
    d_legit = make_url_decision(
        model_probability=0.79,
        homoglyph_res=hg.analyze(legit_url),
        free_host_res=fh.analyze(legit_url, p_legit),
        lexical_res=lex.analyze(legit_url, p_legit),
        parsed=p_legit,
        enable_guard_overrides=True,
    )
    assert d_legit["is_phishing"] is False
    assert d_legit["verdict"] == "legitimate"
    assert d_legit["verdict_source"] == "guard_override"
    assert d_legit["override_reason"] is not None
    assert d_legit["phishing_probability"] <= 0.15

    # 5. Disabled guard overrides -> raw model threshold governs
    d_no_guard = make_url_decision(
        model_probability=0.14,
        homoglyph_res=hg.analyze(homo_url),
        free_host_res=fh.analyze(homo_url, p_homo),
        lexical_res=lex.analyze(homo_url, p_homo),
        parsed=p_homo,
        enable_guard_overrides=False,
    )
    assert d_no_guard["is_phishing"] is False
    assert d_no_guard["verdict_source"] == "model"
    assert d_no_guard["phishing_probability"] == 0.14


def test_explainability_and_inference_service_share_unified_decision():
    assert "make_url_decision" in inspect.getsource(explainability_mod)
    inf_src = (ROOT_DIR / "backend" / "services" / "inference_service.py").read_text(encoding="utf-8")
    assert "make_url_decision(" in inf_src


def test_explainability_engine_propagates_decision_and_short_url_expansion(monkeypatch):
    engine = object.__new__(explainability_mod.TokenExplainabilityEngine)
    engine.sanitizer = URLSanitizer(max_sequence_length=128)
    engine.homoglyph_guard = HomoglyphGuard()
    engine.free_host_analyzer = FreeHostAnalyzer(enable_short_url_expansion=True)
    engine.lexical_analyzer = LexicalEntropyAnalyzer()
    engine.static_embedder = SimpleNamespace(
        extract_static_sequence=lambda toks: np.zeros((128, 300), dtype=np.float32)
    )
    engine.trans_embedder = SimpleNamespace(
        extract_contextual_sequence=lambda toks, raw_url=None: np.zeros((128, 128), dtype=np.float32)
    )
    engine._teacher_model = SimpleNamespace(
        predict_url=lambda emb, aux: (0.12, np.full((128,), 0.01, dtype=np.float32))
    )

    # Mock expansion to simulate bit.ly -> sites.google.com/view/paypal-verify without network
    monkeypatch.setattr(
        engine.free_host_analyzer,
        "safe_expand_short_url",
        lambda raw_url: {
            "attempted": True,
            "expanded": True,
            "final_url": "https://sites.google.com/view/paypal-verify/login",
            "hops": [raw_url, "https://sites.google.com/view/paypal-verify/login"],
            "hop_count": 1,
            "status": "expanded",
        },
    )

    result = engine.explain_url("https://bit.ly/3abcXYZ")
    assert result["url"] == "https://bit.ly/3abcXYZ"
    assert result["inspected_url"] == "https://sites.google.com/view/paypal-verify/login"
    assert result["model_probability"] == 0.12
    assert result["is_phishing"] is True
    assert result["verdict"] == "phishing"
    assert result["verdict_source"] == "guard_override"
    assert result["override_reason"] is not None
    assert "paypal" in result["override_reason"].lower()
    assert any("Expanded Short URL" in ind for ind in result["threat_indicators"])


# ---------------------------------------------------------------------------
# Task 6.2: SSRF-Safe HEAD-Only Short-URL Expansion (Mocked)
# ---------------------------------------------------------------------------

def test_short_url_expansion_head_only_and_redirects(monkeypatch):
    FreeHostAnalyzer._expansion_cache.clear()
    methods_seen = []

    def fake_getaddrinfo(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

    def handler(request: httpx.Request) -> httpx.Response:
        methods_seen.append(request.method)
        assert request.method == "HEAD"
        url_s = str(request.url)
        if url_s == "https://bit.ly/hop1":
            return httpx.Response(301, headers={"location": "https://tinyurl.com/hop2"})
        if url_s == "https://tinyurl.com/hop2":
            return httpx.Response(302, headers={"location": "https://sites.google.com/view/paypal-verify"})
        return httpx.Response(200)

    analyzer = FreeHostAnalyzer(enable_short_url_expansion=True, max_hops=3, timeout_sec=3.0)
    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False) as client:
        res1 = analyzer.safe_expand_short_url("https://bit.ly/hop1", http_client=client)
        res2 = analyzer.safe_expand_short_url("https://bit.ly/hop1", http_client=client)

    assert res1["attempted"] is True
    assert res1["expanded"] is True
    assert res1["hop_count"] == 2
    assert res1["final_url"] == "https://sites.google.com/view/paypal-verify"
    assert res1["status"] == "expanded"
    assert methods_seen == ["HEAD", "HEAD", "HEAD"]
    # Second identical lookup must hit in-memory cache without issuing additional HTTP calls
    assert res2 == res1


def test_short_url_expansion_ssrf_and_safety_limits(monkeypatch):
    FreeHostAnalyzer._expansion_cache.clear()
    analyzer = FreeHostAnalyzer(enable_short_url_expansion=True, max_hops=3, timeout_sec=3.0)

    # Disallowed schemes and literal internal IPs must never invoke HTTP client
    for bad_url in [
        "http://127.0.0.1/admin",
        "http://10.0.0.5/internal",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/secret",
        "ftp://bit.ly/abc",
        "file:///etc/passwd",
    ]:
        res = analyzer.safe_expand_short_url(bad_url)
        assert res["expanded"] is False
        assert res["status"].startswith("blocked_ssrf")

    # Public shortener redirecting to a hostname that resolves to 169.254.169.254 -> blocked on redirect
    def fake_getaddrinfo(host, port, type=0):
        ip = "169.254.169.254" if host == "metadata.internal.test" else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

    def ssrf_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://metadata.internal.test/latest"})

    with httpx.Client(transport=httpx.MockTransport(ssrf_handler), follow_redirects=False) as client:
        ssrf_res = analyzer.safe_expand_short_url("https://bit.ly/ssrf-test", http_client=client)
    assert ssrf_res["expanded"] is False
    assert ssrf_res["status"].startswith("blocked_ssrf_redirect")

    # Max hops cap (infinite loop stops after 3 HEAD requests)
    def loop_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://bit.ly/loop-next"})

    with httpx.Client(transport=httpx.MockTransport(loop_handler), follow_redirects=False) as client:
        loop_res = analyzer.safe_expand_short_url("https://bit.ly/loop-start", http_client=client)
    assert loop_res["hop_count"] == 3
    assert loop_res["status"] == "max_hops_reached"

    # Timeout error handled gracefully
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    with httpx.Client(transport=httpx.MockTransport(timeout_handler), follow_redirects=False) as client:
        to_res = analyzer.safe_expand_short_url("https://bit.ly/slow-url", http_client=client)
    assert to_res["expanded"] is False
    assert to_res["status"] == "expansion_error:ReadTimeout"

    # Disabled toggle skips HTTP entirely
    disabled = FreeHostAnalyzer(enable_short_url_expansion=False)
    off_res = disabled.safe_expand_short_url("https://bit.ly/off")
    assert off_res["attempted"] is False
    assert off_res["expanded"] is False
    assert off_res["status"] == "disabled_by_config"


# ---------------------------------------------------------------------------
# Task 6.3: Path-Aware Free Hosting & Token-Boundary Brand Matching
# ---------------------------------------------------------------------------

def test_path_aware_free_hosting_and_benign_discrimination():
    sanitizer = URLSanitizer()
    fh = FreeHostAnalyzer(enable_short_url_expansion=False)
    lex = LexicalEntropyAnalyzer()
    hg = HomoglyphGuard()

    # Abusive path on sites.google.com
    phish_sites = "https://sites.google.com/view/paypal-verify/login"
    p1 = sanitizer.parse_url(phish_sites)
    r1 = fh.analyze(phish_sites, p1)
    assert r1["is_free_hosting"] is True
    assert r1["matched_free_host"] == "sites.google.com"
    assert "paypal" in r1["abused_brands"]
    assert "verify" in r1["sensitive_keywords_in_path"]
    assert r1["free_hosting_risk_score"] >= 0.85

    # Abusive path on GitHub Pages
    phish_gh = "https://user123.github.io/microsoft-login/auth"
    p2 = sanitizer.parse_url(phish_gh)
    r2 = fh.analyze(phish_gh, p2)
    assert r2["is_free_hosting"] is True
    assert r2["matched_free_host"] == "github.io"
    assert "microsoft" in r2["abused_brands"]
    assert r2["free_hosting_risk_score"] >= 0.85

    # Benign GitHub Pages documentation URL must NOT be auto-overridden as phishing
    benign_gh = "https://mygroups.github.io/docs/getting-started"
    p3 = sanitizer.parse_url(benign_gh)
    r3 = fh.analyze(benign_gh, p3)
    l3 = lex.analyze(benign_gh, p3)
    assert r3["is_free_hosting"] is True
    assert r3["abused_brands"] == []  # must NOT match "ups" inside "mygroups"
    assert l3["spoofed_brands"] == []
    assert r3["free_hosting_risk_score"] < 0.50

    d_benign = make_url_decision(
        model_probability=0.12,
        homoglyph_res=hg.analyze(benign_gh),
        free_host_res=r3,
        lexical_res=l3,
        parsed=p3,
        enable_guard_overrides=True,
    )
    assert d_benign["is_phishing"] is False
    assert d_benign["verdict_source"] == "model"


# ---------------------------------------------------------------------------
# Task 6.4: Optional XLM-RoBERTa IDN Hook (Mocked Encoder)
# ---------------------------------------------------------------------------

def test_optional_xlmr_idn_hook_routes_only_non_ascii(monkeypatch):
    assert has_idn_or_non_ascii(["https", "example", "com"], "https://example.com") is False
    assert has_idn_or_non_ascii(["https", "xn--pypal-4ve", "com"], "https://xn--pypal-4ve.com") is True
    assert has_idn_or_non_ascii(["https", "مثال", "إختبار"], "https://مثال.إختبار") is True

    # Build lightweight extractor bypassing PCA file load so test runs offline without downloading 1.1 GB weights
    ext = object.__new__(ContextualTransformerExtractor)
    ext.transformer_dim = 128
    ext.max_seq_len = 128
    ext.max_subwords = 64
    ext.device = torch.device("cpu")
    ext.keep_models_loaded = True
    ext.enable_xlmr = True
    ext.xlmr_model_name = "xlm-roberta-base"
    ext._xlmr_projection = None
    ext.pca_params = {
        "distilbert": (np.zeros(768, dtype=np.float32), np.eye(768, 43, dtype=np.float32)),
        "distilroberta": (np.zeros(768, dtype=np.float32), np.eye(768, 43, dtype=np.float32)),
        "distilgpt2": (np.zeros(768, dtype=np.float32), np.eye(768, 42, dtype=np.float32)),
    }

    class FakeEncoding(dict):
        def __init__(self, batch):
            self._batch = batch
            max_len = max(len(t) for t in batch)
            super().__init__(input_ids=torch.zeros((len(batch), max_len), dtype=torch.long))

        def word_ids(self, batch_index: int):
            return list(range(len(self._batch[batch_index])))

    class FakeEncoder:
        def __init__(self, val: float):
            self.val = val

        def __call__(self, input_ids):
            b, l = input_ids.shape
            return SimpleNamespace(last_hidden_state=torch.full((b, l, 768), self.val, dtype=torch.float32))

    def fake_tokenizer(clean_batch, **kwargs):
        return FakeEncoding(clean_batch)

    ext._encoders = {
        "distilbert": (fake_tokenizer, FakeEncoder(0.1)),
        "distilroberta": (fake_tokenizer, FakeEncoder(0.2)),
        "distilgpt2": (fake_tokenizer, FakeEncoder(0.3)),
    }

    xlmr_calls = []

    def fake_load_single(hf_name: str, add_prefix: bool):
        xlmr_calls.append(hf_name)
        return fake_tokenizer, FakeEncoder(1.0)

    monkeypatch.setattr(ext, "_load_single_encoder", fake_load_single)

    ascii_toks = ["https", "paypal", "com", "login"]
    idn_toks = ["https", "مثال", "إختبار", "login"]
    out = ext.extract_contextual_batch(
        [ascii_toks, idn_toks],
        raw_urls=["https://paypal.com/login", "https://مثال.إختبار/login"],
    )

    assert out.shape == (2, 128, 128)
    assert out.dtype == np.float32
    assert np.isfinite(out).all()
    assert xlmr_calls == ["xlm-roberta-base"]

    # When XLM-R hook is disabled, XLM-R must not load even for IDN URLs
    ext.enable_xlmr = False
    ext._encoders.pop("xlmr", None)
    xlmr_calls.clear()
    out_ascii_only = ext.extract_contextual_batch([idn_toks], raw_urls=["https://مثال.إختبار/login"])
    assert out_ascii_only.shape == (1, 128, 128)
    assert xlmr_calls == []


# ---------------------------------------------------------------------------
# Task 6.5: Internationalized / Unicode Homoglyph & Punycode Guard Tests
# ---------------------------------------------------------------------------

def test_homoglyph_idn_cyrillic_punycode_arabic_and_cjk():
    hg = HomoglyphGuard()

    # 1. Cyrillic confusable 'а' in paypal
    cyr = hg.analyze("https://p\u0430ypal.com/signin")
    assert cyr["is_homoglyph_attack"] is True
    assert "Cyrillic" in cyr["detected_scripts"]
    assert cyr["has_mixed_script"] is True
    assert cyr["detected_target_brand"] == "paypal"

    # 2. Punycode encoded PayPal Cyrillic lookalike (xn--pypal-4ve.com -> pаypal.com)
    puny = hg.analyze("https://xn--pypal-4ve.com/login")
    assert puny["has_punycode"] is True
    assert "p\u0430ypal.com" in puny["decoded_domain"]
    assert puny["is_homoglyph_attack"] is True
    assert puny["detected_target_brand"] == "paypal"

    # 3. Legitimate pure Arabic IDN (both Unicode and Punycode) with https:// -> no Latin mixed-script
    for arabic_url in [
        "https://\u0645\u062b\u0627\u0644.\u0625\u062e\u062a\u0628\u0627\u0631/page",
        "https://xn--mgbh0fb.xn--kgbechtv/page",
    ]:
        ar = hg.analyze(arabic_url)
        assert ar["detected_scripts"] == ["Arabic"]
        assert ar["has_mixed_script"] is False
        assert ar["is_homoglyph_attack"] is False

    # 4. Legitimate pure Chinese IDN (both Unicode and Punycode) with https:// -> no Latin mixed-script
    for cjk_url in [
        "https://\u4f8b\u5b50.\u6d4b\u8bd5/index.html",
        "https://xn--fsqu00a.xn--0zwm56d/index.html",
    ]:
        cjk = hg.analyze(cjk_url)
        assert cjk["detected_scripts"] == ["EastAsian"]
        assert cjk["has_mixed_script"] is False
        assert cjk["is_homoglyph_attack"] is False

    # 5. Mixed-script attack combining Latin + Arabic or Latin + CJK inside hostname
    mix_ar = hg.analyze("https://paypal-\u0645\u062b\u0627\u0644.com/login")
    assert mix_ar["has_mixed_script"] is True
    assert mix_ar["is_homoglyph_attack"] is True

    mix_cjk = hg.analyze("https://paypal-\u4f8b\u5b50.com/login")
    assert mix_cjk["has_mixed_script"] is True
    assert mix_cjk["is_homoglyph_attack"] is True


def test_homoglyph_guard_avoids_false_positives_on_legit_multilingual_domains():
    """Verify legitimate single-script IDNs & European Latin diacritics are not falsely overridden."""
    hg = HomoglyphGuard()
    for legit_idn in [
        "https://m\u00fcnchen.de/rathaus",
        "https://xn--mnchen-3ya.de/info",
        "https://\u043f\u0440\u0438\u043c\u0435\u0440.\u0438\u0441\u043f\u044b\u0442\u0430\u043d\u0438\u0435/\u0433\u043b\u0430\u0432\u043d\u0430\u044f",
        "https://\u4f8b\u3048.\u30c6\u30b9\u30c8/\u30db\u30fc\u30e0",
        "https://\u0645\u062b\u0627\u0644.\u0625\u062e\u062a\u0628\u0627\u0631/index",
    ]:
        res = hg.analyze(legit_idn)
        assert res["is_homoglyph_attack"] is False, f"False positive on benign IDN: {legit_idn}"
        assert res["homoglyph_risk_score"] < 0.25

    for spoof_idn in [
        "https://p\u0430ypal.com/signin",
        "http://xn--pple-43d.com/login",
        "https://mi\u0441rosoft.com/verify",
        "https://g\u03bf\u03bfgle.com/security",
        "https://\u0430mazon-support.com/update",
    ]:
        res = hg.analyze(spoof_idn)
        assert res["is_homoglyph_attack"] is True, f"Missed spoof IDN: {spoof_idn}"
        assert res["homoglyph_risk_score"] >= 0.90
