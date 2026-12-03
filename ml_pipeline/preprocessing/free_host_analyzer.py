"""
Path-Aware Free-Hosting and SSRF-Safe Short-URL Guard.
Separates trusted hosting/builder root domains from user-controlled paths/subdomains,
inspects URL shortener slugs, and optionally expands known shorteners via
HEAD-only, 3-hop-limited, 3s-timeout, DNS-SSRF-protected requests.
"""
import ipaddress
import re
import socket
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

import httpx

from ..config import (
    ENABLE_SHORT_URL_EXPANSION,
    KNOWN_FREE_HOSTS,
    KNOWN_SHORTENERS,
    SHORT_URL_MAX_HOPS,
    SHORT_URL_TIMEOUT_SEC,
    TARGET_BRANDS,
)


def _is_ip_safe(ip_str: str) -> bool:
    """Returns True ONLY if IP is globally routable (blocks private, loopback, link-local, reserved, multicast, unspecified)."""
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return not (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
    )


def _validate_url_ssrf(url: str) -> Tuple[bool, Optional[str]]:
    """Validates scheme (http/https only) and resolves DNS to block private/loopback/link-local/reserved IPs."""
    try:
        parsed = urllib.parse.urlsplit(url)
    except Exception:
        return False, "malformed_url"

    if parsed.scheme.lower() not in ("http", "https"):
        return False, f"disallowed_scheme:{parsed.scheme}"

    host = parsed.hostname
    if not host:
        return False, "missing_hostname"

    # Reject literal IPs that are unsafe immediately
    try:
        ipaddress.ip_address(host)
        if not _is_ip_safe(host):
            return False, f"blocked_ip:{host}"
        return True, None
    except ValueError:
        pass

    # Resolve hostname via DNS and verify every returned IP address
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return False, f"dns_resolution_failed:{host}"

    if not infos:
        return False, f"dns_empty:{host}"

    for info in infos:
        resolved_ip = info[4][0]
        if not _is_ip_safe(resolved_ip):
            return False, f"blocked_resolved_ip:{resolved_ip}"

    return True, None


class FreeHostAnalyzer:
    _expansion_cache: Dict[str, Dict[str, Any]] = {}

    def __init__(
        self,
        enable_short_url_expansion: Optional[bool] = None,
        max_hops: int = SHORT_URL_MAX_HOPS,
        timeout_sec: float = SHORT_URL_TIMEOUT_SEC,
    ):
        self.known_free_hosts = KNOWN_FREE_HOSTS
        self.known_shorteners = KNOWN_SHORTENERS
        self.target_brands = TARGET_BRANDS
        self.enable_short_url_expansion = (
            ENABLE_SHORT_URL_EXPANSION
            if enable_short_url_expansion is None
            else enable_short_url_expansion
        )
        self.max_hops = max_hops
        self.timeout_sec = timeout_sec

    def is_free_host(self, hostname: str) -> Tuple[bool, Optional[str]]:
        """Checks if hostname ends with or matches a known free hosting domain."""
        host_lower = (hostname or "").lower()
        for fh in self.known_free_hosts:
            if host_lower == fh or host_lower.endswith("." + fh):
                return True, fh
        return False, None

    def is_shortener(self, hostname: str) -> Tuple[bool, Optional[str]]:
        """Checks if hostname matches a known URL shortener service."""
        host_lower = (hostname or "").lower()
        for sh in self.known_shorteners:
            if host_lower == sh or host_lower.endswith("." + sh):
                return True, sh
        return False, None

    def _match_brand(self, brand: str, text: str) -> bool:
        if len(brand) <= 5:
            return re.search(rf"(?<![a-z0-9]){re.escape(brand)}(?![a-z0-9])", text) is not None
        return re.search(rf"(?<![a-z0-9]){re.escape(brand)}", text) is not None

    def safe_expand_short_url(
        self,
        raw_url: str,
        http_client: Optional[httpx.Client] = None,
    ) -> Dict[str, Any]:
        """
        Safely expands a known shortener URL using HEAD-only requests, manual redirects
        (max 3 hops), 3-second timeout, http/https only, and DNS-level SSRF protection
        at every hop. Never fetches or renders response bodies.
        """
        if not self.enable_short_url_expansion:
            return {
                "attempted": False,
                "expanded": False,
                "final_url": raw_url,
                "hops": [],
                "status": "disabled_by_config",
            }

        cache_key = raw_url.strip()
        if cache_key in self._expansion_cache:
            return dict(self._expansion_cache[cache_key])

        current_url = cache_key if "://" in cache_key else f"http://{cache_key}"
        hops: List[str] = [current_url]
        status = "no_redirect"
        owns_client = http_client is None

        client = http_client or httpx.Client(
            follow_redirects=False,
            timeout=self.timeout_sec,
            trust_env=False,
        )
        try:
            for _ in range(self.max_hops):
                ok, err = _validate_url_ssrf(current_url)
                if not ok:
                    status = f"blocked_ssrf:{err}"
                    break

                resp = client.head(current_url)
                if resp.status_code in (301, 302, 303, 307, 308) and "location" in resp.headers:
                    next_url = urllib.parse.urljoin(current_url, resp.headers["location"].strip())
                    ok_next, err_next = _validate_url_ssrf(next_url)
                    if not ok_next:
                        status = f"blocked_ssrf_redirect:{err_next}"
                        break
                    current_url = next_url
                    hops.append(current_url)
                    status = "expanded"
                else:
                    if len(hops) > 1:
                        status = "expanded"
                    else:
                        status = f"terminal_http_{resp.status_code}"
                    break
            else:
                status = "max_hops_reached"
        except Exception as exc:
            status = f"expansion_error:{type(exc).__name__}"
        finally:
            if owns_client:
                client.close()

        result = {
            "attempted": True,
            "expanded": len(hops) > 1 and not status.startswith("blocked_ssrf"),
            "final_url": current_url if not status.startswith("blocked_ssrf") else cache_key,
            "hops": hops,
            "hop_count": max(0, len(hops) - 1),
            "status": status,
        }
        # Bound cache size to avoid unbounded memory growth
        if len(self._expansion_cache) > 2048:
            self._expansion_cache.clear()
        self._expansion_cache[cache_key] = dict(result)
        return result

    def analyze(
        self,
        raw_url: str,
        parsed_components: Optional[Dict[str, Any]] = None,
        allow_network_expansion: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """
        Performs path-aware analysis of free-hosting platforms and shorteners.
        Detects brand abuse embedded in free hosting subdomains, paths, and queries.
        """
        if not parsed_components:
            working = raw_url if "://" in raw_url else "http://" + raw_url
            parsed = urllib.parse.urlsplit(working)
            hostname = (parsed.hostname or "").lower()
            path = parsed.path
            query = parsed.query
        else:
            hostname = (parsed_components.get("hostname", "") or "").lower()
            path = parsed_components.get("path", "")
            query = parsed_components.get("query", "")

        host_lower = hostname.lower()
        is_fh, matched_fh = self.is_free_host(host_lower)
        is_sh, matched_sh = self.is_shortener(host_lower)

        # Optional safe short-URL expansion (only when host is a known shortener)
        expansion_info: Dict[str, Any] = {
            "attempted": False,
            "expanded": False,
            "final_url": raw_url,
            "hops": [],
            "hop_count": 0,
            "status": "not_shortener",
        }
        do_expand = self.enable_short_url_expansion if allow_network_expansion is None else allow_network_expansion
        if is_sh and do_expand:
            expansion_info = self.safe_expand_short_url(raw_url)

        subdomain_part = ""
        if is_fh and matched_fh and host_lower.endswith("." + matched_fh):
            subdomain_part = host_lower[: -len("." + matched_fh)]

        # Check for brand impersonation inside user-controlled parts (subdomain, path, query)
        abused_brands: List[str] = []
        user_controlled_text = f"{subdomain_part} {path.lower()} {query.lower()}"

        for brand in self.target_brands:
            if self._match_brand(brand, user_controlled_text):
                abused_brands.append(brand)

        # Shortener specific inspection
        shortener_slug = ""
        slug_entropy = 0.0
        shortener_risk = 0.0
        if is_sh:
            shortener_slug = path.strip("/")
            if shortener_slug:
                from .lexical_entropy import calculate_entropy
                slug_entropy = calculate_entropy(shortener_slug)
                for b in self.target_brands:
                    if self._match_brand(b, shortener_slug.lower()) and b not in abused_brands:
                        abused_brands.append(b)
            shortener_risk = 0.65 if abused_brands else 0.40

        # Free hosting risk calculation
        free_host_risk = 0.0
        found_keywords: List[str] = []
        if is_fh:
            sensitive_keywords = [
                "login", "signin", "verify", "secure", "account",
                "update", "banking", "wallet", "recover", "support",
                "auth", "credential", "password",
            ]
            found_keywords = [
                kw for kw in sensitive_keywords
                if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", user_controlled_text)
            ]
            if abused_brands:
                free_host_risk = 0.92  # Brand impersonated on free hosting
            elif found_keywords:
                free_host_risk = 0.85  # Credential/login keywords in user path/subdomain on free host
            else:
                free_host_risk = 0.35  # Mild baseline scrutiny only

        overall_risk = max(free_host_risk, shortener_risk)

        return {
            "is_free_hosting": is_fh,
            "matched_free_host": matched_fh,
            "user_controlled_subdomain": subdomain_part,
            "sensitive_keywords_in_path": found_keywords,
            "is_url_shortener": is_sh,
            "matched_shortener": matched_sh,
            "shortener_slug": shortener_slug,
            "shortener_slug_entropy": round(slug_entropy, 3),
            "short_url_expansion": expansion_info,
            "abused_brands": sorted(set(abused_brands)),
            "free_hosting_risk_score": round(overall_risk, 4),
            "flag_reason": (
                f"Target brand(s) {sorted(set(abused_brands))} abused on free hosting service ({matched_fh})"
                if is_fh and abused_brands
                else f"Free hosting platform ({matched_fh}) with sensitive auth keywords ({found_keywords})"
                if is_fh and found_keywords
                else f"URL shortener ({matched_sh}) masking destination"
                if is_sh
                else None
            ),
        }
