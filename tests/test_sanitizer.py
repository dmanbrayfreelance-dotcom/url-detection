"""
Phase 2 Unit Tests for URLSanitizer and Training Vocabulary.
Covers normal URLs, missing schemes, IP hosts, '@' redirects, very long URLs
(128-token truncation & padding), Unicode/Punycode hosts, empty input,
stopword removal with preserved original offsets, and vocab.json verification.
"""
import json
from pathlib import Path
from ml_pipeline.preprocessing.url_sanitizer import URLSanitizer

VOCAB_PATH = Path(__file__).resolve().parent.parent / "ml_pipeline" / "artifacts" / "vocab.json"


def test_normal_url_parsing_and_categories():
    s = URLSanitizer(max_sequence_length=128, remove_stopwords=True)
    url = "https://www.paypal.com/signin/verify?session=123"
    parsed = s.parse_url(url)
    assert parsed["scheme"] == "https"
    assert parsed["hostname"] == "www.paypal.com"
    assert parsed["path"] == "/signin/verify"
    assert parsed["query"] == "session=123"

    # Full token view preserves original offsets & correctly tags hostname
    all_toks = s.tokenize_url(url, remove_stopwords=False, keep_delimiters=True)
    reconstructed = "".join(t["token"] for t in all_toks)
    assert reconstructed == url
    by_tok = {t["token"]: t for t in all_toks}
    assert by_tok["paypal"]["category"] == "hostname"
    assert by_tok["signin"]["category"] == "path"
    assert by_tok["session"]["category"] == "query"

    # Stopword removal removes https, www, com while preserving original start/end positions
    filtered = s.tokenize_url(url, remove_stopwords=True, keep_delimiters=False)
    filtered_strs = [t["token"] for t in filtered]
    assert "https" not in filtered_strs
    assert "www" not in filtered_strs
    assert "com" not in filtered_strs
    assert "paypal" in filtered_strs
    for t in filtered:
        assert url[t["start"]:t["end"]] == t["token"]


def test_configurable_stopword_removal():
    url = "https://www.example.com/index.html"
    s_on = URLSanitizer(remove_stopwords=True)
    s_off = URLSanitizer(remove_stopwords=False)
    assert s_on.get_token_strings(url) == ["example"]
    assert s_off.get_token_strings(url) == ["https", "www", "example", "com", "index", "html"]


def test_url_without_scheme():
    s = URLSanitizer()
    parsed = s.parse_url("login.microsoftonline.com/common/oauth2")
    assert parsed["has_explicit_scheme"] is False
    assert parsed["scheme"] == ""
    assert parsed["hostname"] == "login.microsoftonline.com"
    assert parsed["canonical_url"].startswith("http://")
    toks = s.get_token_strings("login.microsoftonline.com/common/oauth2")
    assert "microsoftonline" in toks
    assert "oauth2" in toks


def test_ip_host():
    s = URLSanitizer()
    url = "http://192.168.1.105:8080/paypal-login/index.php"
    parsed = s.parse_url(url)
    assert parsed["hostname"] == "192.168.1.105"
    assert parsed["port"] == 8080
    toks = s.get_token_strings(url)
    assert "192" in toks and "8080" in toks
    assert "php" not in toks and "index" not in toks


def test_at_symbol_redirect():
    s = URLSanitizer()
    url = "http://google.com@phishing-host.org/auth/login"
    parsed = s.parse_url(url)
    assert parsed["username"] == "google.com"
    assert parsed["hostname"] == "phishing-host.org"
    all_toks = s.tokenize_url(url, remove_stopwords=False, keep_delimiters=True)
    assert any(t["token"] == "@" and t["category"] == "delimiter" for t in all_toks)


def test_very_long_url_truncation_and_padding():
    s = URLSanitizer(max_sequence_length=128, remove_stopwords=True)
    long_url = "https://example.org/" + "/".join(f"seg{i}" for i in range(200))
    trunc = s.get_token_strings(long_url, pad=False)
    assert len(trunc) == 128

    short_url = "https://example.org/login"
    padded = s.get_token_strings(short_url, pad=True)
    assert len(padded) == 128
    assert padded[-1] == "<PAD>"

    idx_padded = s.pad_or_truncate_indices([2, 3, 4], pad_val=0)
    assert len(idx_padded) == 128
    assert idx_padded[:3] == [2, 3, 4] and idx_padded[3:] == [0] * 125

    idx_trunc = s.pad_or_truncate_indices(list(range(200)), pad_val=0)
    assert len(idx_trunc) == 128


def test_unicode_and_punycode_hosts():
    s = URLSanitizer()
    u_cyr = "https://pаypal.com/signin"
    p_cyr = s.parse_url(u_cyr)
    assert p_cyr["hostname"] == "pаypal.com"
    assert "pаypal" in s.get_token_strings(u_cyr)

    u_puny = "https://www.xn--pple-43d.com/login"
    p_puny = s.parse_url(u_puny)
    assert p_puny["hostname"] == "www.xn--pple-43d.com"
    toks = s.get_token_strings(u_puny)
    assert "xn" in toks and "pple" in toks and "login" in toks


def test_empty_input():
    s = URLSanitizer()
    parsed = s.parse_url("")
    assert parsed["hostname"] == ""
    assert parsed["canonical_url"] == ""
    assert s.tokenize_url("") == []
    assert s.get_token_strings("   ") == []
    padded = s.get_token_strings("", pad=True)
    assert len(padded) == 128 and all(t == "<PAD>" for t in padded)


def test_vocab_artifact_built_from_train_only():
    assert VOCAB_PATH.exists(), f"Missing vocab artifact: {VOCAB_PATH}"
    data = json.loads(VOCAB_PATH.read_text(encoding="utf-8"))
    meta = data["metadata"]
    vocab = data["token_to_id"]
    assert meta["source_split"] == "data/processed/train.csv"
    assert meta["train_urls"] == 24000
    assert vocab["<PAD>"] == 0
    assert vocab["<UNK>"] == 1
    assert len(vocab) <= 20000
    for sw in ("www", "http", "https", "com", "html", "php", "index"):
        assert sw not in vocab
