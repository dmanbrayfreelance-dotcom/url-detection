"""
URL Input Validation & Normalization Helper (Task 8.2).
Enforces:
  - Non-empty string within MAX_URL_LENGTH (2048 characters)
  - No embedded whitespace/control characters
  - `http` / `https` scheme only (missing scheme prefixed with `http://`)
  - Valid non-empty hostname
Raises `ValueError` with a descriptive message suitable for HTTP 400 responses.
"""
import urllib.parse

MAX_URL_LENGTH = 2048


def validate_and_normalize_url(raw_url: str) -> str:
    """Validates raw URL input and returns cleaned `http://`/`https://` URL string."""
    if not raw_url or not isinstance(raw_url, str) or not raw_url.strip():
        raise ValueError("Target URL cannot be empty")

    cleaned = raw_url.strip()
    if len(cleaned) > MAX_URL_LENGTH:
        raise ValueError(f"URL exceeds maximum allowed length of {MAX_URL_LENGTH} characters (got {len(cleaned)})")

    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise ValueError("URL cannot contain whitespace or control characters")

    # Detect explicit scheme even without '://' (e.g. javascript:, data:, file:, ftp:)
    parsed_initial = urllib.parse.urlsplit(cleaned)
    if parsed_initial.scheme:
        scheme_lower = parsed_initial.scheme.lower()
        if scheme_lower not in ("http", "https"):
            # Handle host:port mistakenly parsed as scheme when no '://' is present
            if "://" not in cleaned and parsed_initial.path.split("/", 1)[0].isdigit():
                cleaned = f"http://{cleaned}"
            else:
                raise ValueError(f"Unsupported URL scheme '{scheme_lower}'. Only http and https are allowed.")
    else:
        cleaned = f"http://{cleaned}"

    parsed = urllib.parse.urlsplit(cleaned)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError(f"Unsupported URL scheme '{parsed.scheme}'. Only http and https are allowed.")

    if not parsed.hostname or not parsed.netloc:
        raise ValueError("URL must include a valid hostname")

    return cleaned
