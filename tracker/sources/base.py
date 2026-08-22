"""Shared plumbing for exchange scrapers."""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Sequence

import requests

from tracker.config import Config
from tracker.models import Announcement

log = logging.getLogger(__name__)

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


class SourceError(RuntimeError):
    """A source could not be fetched."""


def new_session(extra_headers: dict[str, str] | None = None) -> requests.Session:
    """A session that looks like a browser -- both exchanges reject bare clients."""
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": BROWSER_UA,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
            # No brotli: requests cannot decode it unless the optional brotli package
            # is present, and a failed decode surfaces as a JSON parse error.
            "Accept-Encoding": "gzip, deflate",
            "Connection": "keep-alive",
        }
    )
    if extra_headers:
        session.headers.update(extra_headers)
    return session


def get_json(
    session: requests.Session,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    timeout: int = 30,
    attempts: int = 3,
    on_retry=None,
) -> Any:
    """GET a JSON document, retrying transient failures with backoff."""
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            response = session.get(url, params=params, timeout=timeout)
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, json.JSONDecodeError, ValueError) as exc:
            last_error = exc
            if attempt == attempts:
                break
            delay = 2 ** attempt
            log.warning("GET %s failed (%s); retrying in %ss", url, exc, delay)
            if on_retry is not None:
                try:
                    on_retry()
                except Exception:  # noqa: BLE001 - a failed refresh shouldn't mask the retry
                    log.debug("retry hook failed", exc_info=True)
            time.sleep(delay)
    raise SourceError(f"GET {url} failed after {attempts} attempts: {last_error}") from last_error


def first_value(payload: dict[str, Any], keys: Sequence[str]) -> Any:
    """Return the first non-empty value among `keys`.

    Both exchanges rename JSON fields without notice, so every field we read is
    looked up through a list of known aliases rather than a single hard-coded key.
    """
    for key in keys:
        if key in payload:
            value = payload[key]
            if value not in (None, "", "null", "-"):
                return value
    lowered = {str(k).lower(): v for k, v in payload.items()}
    for key in keys:
        value = lowered.get(key.lower())
        if value not in (None, "", "null", "-"):
            return value
    return None


def parse_timestamp(value: object, formats: Iterable[str], tz) -> datetime | None:
    """Parse an exchange timestamp into a tz-aware datetime, or None."""
    if value in (None, ""):
        return None
    text = str(value).strip()
    if not text:
        return None
    for fmt in formats:
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return parsed.replace(tzinfo=tz) if parsed.tzinfo is None else parsed.astimezone(tz)
    try:  # ISO-8601 fallback
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        log.debug("Unparseable timestamp: %r", text)
        return None
    return parsed.replace(tzinfo=tz) if parsed.tzinfo is None else parsed.astimezone(tz)


class Source:
    """Base class for exchange sources."""

    name = "source"
    exchange = "?"

    def __init__(self, config: Config) -> None:
        self.config = config
        self.fixture: Path | None = None

    def use_fixture(self, path: Path) -> None:
        """Read a recorded payload from disk instead of calling the exchange."""
        self.fixture = path

    def _load_fixture(self) -> Any:
        assert self.fixture is not None
        return json.loads(self.fixture.read_text(encoding="utf-8"))

    def fetch(self) -> list[Announcement]:
        raise NotImplementedError

    def parse(self, payload: Any) -> list[Announcement]:
        raise NotImplementedError
