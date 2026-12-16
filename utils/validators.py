"""
utils/validators.py — URL validation and basic input sanitization.

Only *public* Instagram content URLs are accepted. We do not attempt to
detect/bypass private-account walls here — that's enforced downstream by
the extractor simply failing (it has no session/login), which is the
correct behavior: fail closed, never silently escalate privileges.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

_IG_HOST_RE = re.compile(r"^(www\.)?instagram\.com$", re.IGNORECASE)

# Matches /p/<shortcode>/, /reel/<shortcode>/, /reels/<shortcode>/, /tv/<shortcode>/
_IG_PATH_RE = re.compile(r"^/(p|reel|reels|tv)/([A-Za-z0-9_-]+)/?", re.IGNORECASE)

# Defensive cap — nobody pastes a legitimate 2000-char Instagram URL.
_MAX_URL_LEN = 500


class InvalidInstagramURL(ValueError):
    pass


def extract_instagram_urls(text: str) -> list[str]:
    """Pull every candidate Instagram URL out of a free-text message."""
    if not text:
        return []
    candidates = re.findall(r"https?://[^\s]+", text)
    return [u for u in candidates if is_supported_instagram_url(u)]


def is_supported_instagram_url(url: str) -> bool:
    try:
        normalize_instagram_url(url)
        return True
    except InvalidInstagramURL:
        return False


def normalize_instagram_url(url: str) -> str:
    """
    Validate and normalize a URL to a canonical, safe form
    (https://www.instagram.com/<type>/<shortcode>/).

    Raises InvalidInstagramURL with a human-readable reason on failure.
    This is also our first line of defense against command/argument
    injection: only a tightly-matched shape ever reaches the downloader.
    """
    if not url or len(url) > _MAX_URL_LEN:
        raise InvalidInstagramURL("URL missing or too long.")

    url = url.strip()

    try:
        parsed = urlparse(url)
    except ValueError as exc:
        raise InvalidInstagramURL(f"Could not parse URL: {exc}") from exc

    if parsed.scheme not in ("http", "https"):
        raise InvalidInstagramURL("Only http/https URLs are supported.")

    if not _IG_HOST_RE.match(parsed.netloc):
        raise InvalidInstagramURL("Only instagram.com links are supported.")

    match = _IG_PATH_RE.match(parsed.path)
    if not match:
        raise InvalidInstagramURL(
            "Link must point to a post, reel, or IGTV video (/p/, /reel/, /tv/)."
        )

    kind = match.group(1).lower()
    shortcode = match.group(2)

    # Shortcodes are base64url-ish; this also blocks any shell-metacharacter smuggling.
    if not re.fullmatch(r"[A-Za-z0-9_-]{2,64}", shortcode):
        raise InvalidInstagramURL("Malformed shortcode in URL.")

    return f"https://www.instagram.com/{kind}/{shortcode}/"
