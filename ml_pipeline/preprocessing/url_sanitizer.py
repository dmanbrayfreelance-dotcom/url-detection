"""
URL Sanitizer and Delimiter-Aware Tokenizer.
Inspects raw URLs without live-network visits or DNS resolutions.
Provides URL normalization, delimiter-aware segmentation, configurable
stopword removal with original character position preservation,
128-token truncation/padding, and domain/path/query extraction.
"""
import re
import urllib.parse
from typing import List, Dict, Any, Optional, Set

URL_DELIMITERS: Set[str] = {"/", ".", "-", "_", "?", "=", "&", "%", "@", ":", "~", "+", "#", ";"}

DEFAULT_URL_STOPWORDS: Set[str] = {
    "www", "http", "https", "ftp", "com", "html", "htm", "php", "aspx", "jsp", "index"
}

DEFAULT_ENGLISH_STOPWORDS: Set[str] = {
    "a", "an", "the", "and", "or", "but", "if", "of", "to", "in", "on", "for", "with",
    "is", "are", "was", "were", "be", "been", "being", "by", "at", "as", "from", "that",
    "this", "it", "its", "into", "onto", "about", "over", "under", "above", "below",
    "between", "through", "during", "before", "after", "such", "no", "nor", "not",
    "only", "own", "same", "so", "than", "too", "very", "can", "will", "just", "should",
    "now", "have", "has", "had", "do", "does", "did",
}


def _load_default_stopwords() -> Set[str]:
    """Combines URL-meaningless tokens with English stopwords (local NLTK if cached, else built-in)."""
    sw = set(DEFAULT_URL_STOPWORDS) | set(DEFAULT_ENGLISH_STOPWORDS)
    try:
        from nltk.corpus import stopwords as nltk_sw
        sw |= set(nltk_sw.words("english"))
    except Exception:
        pass
    return sw


DEFAULT_STOPWORDS: Set[str] = _load_default_stopwords()


class URLSanitizer:
    def __init__(
        self,
        max_sequence_length: int = 128,
        remove_stopwords: bool = True,
        stopwords: Optional[Set[str]] = None,
    ):
        self.max_seq_len = max_sequence_length
        self.remove_stopwords = remove_stopwords
        self.stopwords: Set[str] = set(stopwords) if stopwords is not None else set(DEFAULT_STOPWORDS)
        # Delimiters commonly found in URLs: / . - _ ? = & % @ : ~ + # ;
        self.delimiter_regex = re.compile(r"([/\.\-_?=&%@:~+#;])")

    def normalize_url(self, raw_url: str) -> str:
        """Normalizes whitespace, scheme/host casing, and default ports without network calls."""
        if not raw_url or not raw_url.strip():
            return ""
        cleaned = raw_url.strip()
        working = cleaned if "://" in cleaned else f"http://{cleaned}"
        try:
            parsed = urllib.parse.urlsplit(working)
        except Exception:
            return cleaned.lower()

        scheme = (parsed.scheme or "http").lower()
        netloc = parsed.netloc.lower()
        if netloc.endswith(":80") and scheme == "http":
            netloc = netloc[:-3]
        elif netloc.endswith(":443") and scheme == "https":
            netloc = netloc[:-4]
        path = parsed.path or ""
        query = f"?{parsed.query}" if parsed.query else ""
        fragment = f"#{parsed.fragment}" if parsed.fragment else ""
        return f"{scheme}://{netloc}{path}{query}{fragment}"

    def parse_url(self, raw_url: str) -> Dict[str, Any]:
        """Safely decomposes URL into structural parts without visiting the page."""
        cleaned_url = (raw_url or "").strip()
        if not cleaned_url:
            return {
                "raw_url": raw_url or "",
                "canonical_url": "",
                "has_explicit_scheme": False,
                "scheme": "",
                "netloc": "",
                "hostname": "",
                "port": None,
                "username": None,
                "password": None,
                "path": "",
                "query": "",
                "fragment": "",
            }

        if not cleaned_url.lower().startswith(("http://", "https://", "ftp://")):
            working_url = "http://" + cleaned_url
            has_explicit_scheme = False
        else:
            working_url = cleaned_url
            has_explicit_scheme = True

        try:
            parsed = urllib.parse.urlsplit(working_url)
        except Exception:
            parsed = urllib.parse.urlsplit("http://malformed.invalid/")

        scheme = parsed.scheme.lower() if has_explicit_scheme else ""
        netloc = parsed.netloc.lower()
        path = parsed.path
        query = parsed.query
        fragment = parsed.fragment
        username = parsed.username
        password = parsed.password
        hostname = (parsed.hostname or "").lower()
        try:
            port = parsed.port
        except ValueError:
            port = None

        return {
            "raw_url": raw_url,
            "canonical_url": self.normalize_url(cleaned_url),
            "has_explicit_scheme": has_explicit_scheme,
            "scheme": scheme,
            "netloc": netloc,
            "hostname": hostname,
            "port": port,
            "username": username,
            "password": password,
            "path": path,
            "query": query,
            "fragment": fragment,
        }

    def tokenize_url(
        self,
        raw_url: str,
        remove_stopwords: Optional[bool] = None,
        keep_delimiters: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        Tokenizes the URL into structured tokens with segment categories
        (scheme, hostname, path, query, delimiter), original character offsets
        (start, end), and original_index so heatmaps always align with raw text.
        """
        cleaned = (raw_url or "").strip()
        if not cleaned:
            return []

        do_stop = self.remove_stopwords if remove_stopwords is None else remove_stopwords
        raw_parts = self.delimiter_regex.split(cleaned)
        tokens: List[Dict[str, Any]] = []

        scheme_sep_idx = cleaned.find("://")
        host_start = scheme_sep_idx + 3 if scheme_sep_idx != -1 else 0
        current_offset = 0
        in_query = False
        orig_idx = 0

        for part in raw_parts:
            if not part:
                continue
            start = current_offset
            end = current_offset + len(part)
            current_offset = end

            if part == "?":
                in_query = True

            if part in URL_DELIMITERS:
                category = "delimiter"
            elif in_query:
                category = "query"
            elif scheme_sep_idx != -1 and end <= scheme_sep_idx:
                category = "scheme"
            elif (not in_query) and not any(sep in cleaned[host_start:start] for sep in ("/", "?", "#")):
                category = "hostname"
            else:
                category = "path"

            is_stop = (category != "delimiter") and (part.lower() in self.stopwords)

            tok_dict = {
                "token": part,
                "category": category,
                "start": start,
                "end": end,
                "length": len(part),
                "original_index": orig_idx,
                "is_stopword": is_stop,
            }
            orig_idx += 1

            if not keep_delimiters and category == "delimiter":
                continue
            if do_stop and is_stop:
                continue
            tokens.append(tok_dict)

        return tokens

    def get_token_strings(
        self,
        raw_url: str,
        remove_stopwords: Optional[bool] = None,
        include_delimiters: bool = False,
        pad: bool = False,
        pad_token: str = "<PAD>",
    ) -> List[str]:
        """
        Returns ordered list of normalized lowercase token strings, truncated to
        max_seq_len (and optionally padded to max_seq_len with pad_token).
        """
        tok_objs = self.tokenize_url(
            raw_url,
            remove_stopwords=remove_stopwords,
            keep_delimiters=include_delimiters,
        )
        tok_strs = [t["token"].lower() for t in tok_objs]
        # Never re-inject stopwords; map all-stopword non-empty URLs to <UNK>
        if not tok_strs and (raw_url or "").strip():
            tok_strs = ["<UNK>"]

        tok_strs = tok_strs[: self.max_seq_len]
        if pad and len(tok_strs) < self.max_seq_len:
            tok_strs = tok_strs + [pad_token] * (self.max_seq_len - len(tok_strs))
        return tok_strs

    def get_enhanced_token_strings(
        self,
        raw_url: str,
        pad: bool = False,
        pad_token: str = "<PAD>",
    ) -> List[str]:
        """
        Enhanced structural URL tokenization preserving scheme, subdomain/domain/TLD,
        path/query segments, meaningful delimiters, and Unicode tokens (1:1 aligned
        with `tokenize_url(..., remove_stopwords=False, keep_delimiters=True)`).
        """
        tok_objs = self.tokenize_url(
            raw_url,
            remove_stopwords=False,
            keep_delimiters=True,
        )
        tok_strs = [t["token"].lower() for t in tok_objs]
        if not tok_strs and (raw_url or "").strip():
            tok_strs = ["<UNK>"]
        tok_strs = tok_strs[: self.max_seq_len]
        if pad and len(tok_strs) < self.max_seq_len:
            tok_strs = tok_strs + [pad_token] * (self.max_seq_len - len(tok_strs))
        return tok_strs

    def pad_or_truncate_indices(self, indices: List[int], pad_val: int = 0) -> List[int]:
        """Pads with pad_val or truncates token integer indices to max_sequence_length."""
        if len(indices) >= self.max_seq_len:
            return indices[: self.max_seq_len]
        return indices + [pad_val] * (self.max_seq_len - len(indices))
