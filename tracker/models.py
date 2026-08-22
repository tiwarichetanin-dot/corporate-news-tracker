"""Core data model shared by every source."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def clean_text(value: object) -> str:
    """Strip HTML tags, entities and repeated whitespace out of exchange text."""
    if value is None:
        return ""
    text = str(value)
    text = text.replace("&amp;", "&").replace("&nbsp;", " ")
    text = text.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
    text = _TAG_RE.sub(" ", text)
    text = _WS_RE.sub(" ", text)
    return text.strip()


def truncate(text: str, limit: int) -> str:
    if limit <= 0 or len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


@dataclass(frozen=True)
class Announcement:
    """One corporate announcement, normalised across exchanges."""

    exchange: str           # "NSE" or "BSE"
    source_id: str          # exchange-native id, used for de-duplication
    company: str            # company name
    ticker: str             # NSE symbol or BSE scrip code
    headline: str           # what happened (subject / headline)
    category: str           # exchange-assigned category, when available
    details: str            # longer body text, when available
    announced_at: datetime | None   # tz-aware, exchange dissemination time
    url: str                # attachment / filing link

    @property
    def key(self) -> str:
        """Stable de-duplication key."""
        ident = self.source_id or self._fingerprint()
        return f"{self.exchange}:{ident}"

    def _fingerprint(self) -> str:
        stamp = self.announced_at.isoformat() if self.announced_at else ""
        raw = "|".join([self.ticker, self.company, self.headline, stamp])
        return "h" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]

    def sort_value(self) -> float:
        return self.announced_at.timestamp() if self.announced_at else 0.0
