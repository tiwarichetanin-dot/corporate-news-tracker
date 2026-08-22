"""NSE corporate announcements.

NSE's JSON API is only served to clients that already hold the cookies handed
out by the HTML pages, so every session is bootstrapped by visiting the home
page and the announcements page before the API is called.
"""

from __future__ import annotations

import logging
from typing import Any

from tracker.models import Announcement, clean_text, truncate
from tracker.sources.base import Source, SourceError, first_value, get_json, new_session, parse_timestamp

log = logging.getLogger(__name__)

HOME_URL = "https://www.nseindia.com/"
BOOTSTRAP_URL = "https://www.nseindia.com/companies-listing/corporate-filings-announcements"
API_URL = "https://www.nseindia.com/api/corporate-announcements"

DATE_FORMATS = (
    "%d-%b-%Y %H:%M:%S",
    "%d-%b-%Y %H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%d-%m-%Y %H:%M:%S",
    "%d-%b-%Y",
)

# Field aliases, most specific first -- NSE has shipped several spellings.
ID_KEYS = ("seq_id", "seqId", "seqNumber", "id")
COMPANY_KEYS = ("sm_name", "smName", "companyName", "comp", "issuer", "symbol")
SYMBOL_KEYS = ("symbol", "sm_symbol", "tradingSymbol")
HEADLINE_KEYS = ("desc", "subject", "sub", "descriptor", "attchmntText")
DETAIL_KEYS = ("attchmntText", "smIndustry", "desc")
TIME_KEYS = ("exchdisstime", "an_dt", "sort_date", "broadcastdate", "dissemDT", "date")
URL_KEYS = ("attchmntFile", "attchmntfile", "fileName", "file")


class NSESource(Source):
    name = "nse"
    exchange = "NSE"

    def fetch(self) -> list[Announcement]:
        if self.fixture is not None:
            return self.parse(self._load_fixture())

        session = new_session({"Referer": BOOTSTRAP_URL, "Host": "www.nseindia.com"})
        self._bootstrap(session)
        payload = get_json(
            session,
            API_URL,
            params={"index": "equities"},
            timeout=self.config.request_timeout,
            # A 401/403 mid-run usually means the cookie jar expired; re-prime it.
            on_retry=lambda: self._bootstrap(session, quiet=True),
        )
        return self.parse(payload)

    def _bootstrap(self, session, quiet: bool = False) -> None:
        """Pick up the cookies NSE requires before it will answer the API."""
        for url in (HOME_URL, BOOTSTRAP_URL):
            try:
                session.get(url, timeout=self.config.request_timeout)
            except Exception as exc:  # noqa: BLE001 - bootstrap is best-effort
                if not quiet:
                    log.warning("NSE bootstrap request to %s failed: %s", url, exc)
        if not session.cookies:
            log.warning("NSE handed out no cookies; the API call may be rejected")

    def parse(self, payload: Any) -> list[Announcement]:
        rows = _rows(payload)
        announcements = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            announcement = self._to_announcement(row)
            if announcement is not None:
                announcements.append(announcement)
        return announcements

    def _to_announcement(self, row: dict[str, Any]) -> Announcement | None:
        symbol = clean_text(first_value(row, SYMBOL_KEYS))
        company = clean_text(first_value(row, COMPANY_KEYS)) or symbol
        headline = clean_text(first_value(row, HEADLINE_KEYS))
        details = clean_text(first_value(row, DETAIL_KEYS))
        if details == headline:
            details = ""
        if not company and not headline:
            return None

        announced_at = parse_timestamp(first_value(row, TIME_KEYS), DATE_FORMATS, self.config.tz)
        return Announcement(
            exchange=self.exchange,
            source_id=clean_text(first_value(row, ID_KEYS)),
            company=company,
            ticker=symbol,
            headline=headline or "(no subject given)",
            category=clean_text(first_value(row, ("smIndustry", "category", "csvName"))),
            details=truncate(details, self.config.max_detail_chars),
            announced_at=announced_at,
            url=clean_text(first_value(row, URL_KEYS)),
        )


def _rows(payload: Any) -> list[Any]:
    """NSE returns a bare list, sometimes wrapped in a container object."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("data", "rows", "records", "Table"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
        return []
    raise SourceError(f"Unexpected NSE payload type: {type(payload).__name__}")
