"""URL validation. Only canonical Instagram post/reel/tv links are accepted."""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

_CANDIDATE_RE = re.compile(
    r"(?<![\w.@-])(?:https?://)?(?:[a-z0-9-]+\.)?(?:instagram\.com|instagr\.am)/[^\s<>\"']*",
    re.IGNORECASE,
)
_PATH_RE = re.compile(r"^/(?:[A-Za-z0-9_.]{1,30}/)?(p|reel|reels|tv)/([A-Za-z0-9_-]{5,20})/?$")
_ALLOWED_HOSTS = {"instagram.com", "www.instagram.com", "m.instagram.com", "instagr.am", "www.instagr.am"}
_TRAILING = ").,!?;:]}>'\""


@dataclass(frozen=True)
class InstagramLink:
    kind: str       # "p", "reel" or "tv"
    shortcode: str
    url: str        # canonical URL, rebuilt from validated parts only


def parse_instagram_url(text: str | None) -> InstagramLink | None:
    """Return a canonical link for the first valid Instagram URL in ``text``."""
    if not text:
        return None
    for match in _CANDIDATE_RE.finditer(text):
        raw = match.group(0).rstrip(_TRAILING)
        if not raw.lower().startswith(("http://", "https://")):
            raw = "https://" + raw
        try:
            parts = urlsplit(raw)
            host = (parts.hostname or "").lower()
        except ValueError:
            continue
        if host not in _ALLOWED_HOSTS:
            continue
        found = _PATH_RE.match(parts.path)
        if not found:
            continue
        kind, code = found.groups()
        kind = "reel" if kind == "reels" else kind
        return InstagramLink(kind=kind, shortcode=code, url=f"https://www.instagram.com/{kind}/{code}/")
    return None


def mentions_instagram(text: str | None) -> bool:
    return bool(text) and bool(_CANDIDATE_RE.search(text or ""))
