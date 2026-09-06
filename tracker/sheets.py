"""Google Sheets destination."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Iterable, Sequence

from tracker.config import Config, ConfigError
from tracker.models import Announcement

log = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.file",
]

HEADER = [
    "Announcement ID",
    "Exchange",
    "Company Name",
    "Symbol / Scrip Code",
    "What Happened",
    "Category",
    "Details",
    "Announcement Time (IST)",
    "Announcement Time (ISO)",
    "Link",
    "Recorded At",
]

ID_COLUMN = 1  # 1-based, matches "Announcement ID"

# The Focus tab is a view, not a log: it is cleared and rewritten every run.
FOCUS_HEADER = [
    "#",
    "Score",
    "Signal",
    "Company",
    "Ticker",
    "What happened",
    "Why it matters",
    "Event",
    "Time (IST)",
    "Link",
]


def format_row(announcement: Announcement, config: Config, recorded_at: datetime | None = None) -> list[str]:
    """Flatten one announcement into the sheet's column order."""
    recorded_at = recorded_at or datetime.now(config.tz)
    when = announcement.announced_at
    return [
        announcement.key,
        announcement.exchange,
        announcement.company,
        announcement.ticker,
        announcement.headline,
        announcement.category,
        announcement.details,
        when.strftime("%d-%b-%Y %H:%M:%S") if when else "",
        when.isoformat() if when else "",
        announcement.url,
        recorded_at.strftime("%d-%b-%Y %H:%M:%S"),
    ]


class SheetWriter:
    """Appends announcement rows to a worksheet, newest run last."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self._worksheet = None
        self._book = None

    # -- connection -------------------------------------------------------
    def _credentials(self):
        try:
            from google.oauth2.service_account import Credentials
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise ConfigError(
                "google-auth is not installed. Run: pip install -r requirements.txt"
            ) from exc

        if self.config.service_account_json:
            try:
                info = json.loads(self.config.service_account_json)
            except json.JSONDecodeError as exc:
                raise ConfigError("GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON") from exc
            return Credentials.from_service_account_info(info, scopes=SCOPES)
        return Credentials.from_service_account_file(self.config.service_account_file, scopes=SCOPES)

    def _spreadsheet(self):
        """Open the spreadsheet once and reuse it for every tab."""
        if self._book is not None:
            return self._book

        try:
            import gspread
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise ConfigError(
                "gspread is not installed. Run: pip install -r requirements.txt"
            ) from exc

        client = gspread.authorize(self._credentials())
        try:
            if self.config.spreadsheet_id:
                self._book = client.open_by_key(self.config.spreadsheet_id)
            else:
                self._book = client.open_by_url(self.config.spreadsheet_url)
        except Exception as exc:  # noqa: BLE001 - turn API errors into actionable advice
            raise ConfigError(
                f"Could not open the spreadsheet ({exc}). Check GOOGLE_SHEETS_ID and make sure the "
                "sheet is shared with the service account's client_email as an Editor."
            ) from exc
        return self._book

    def worksheet(self):
        """Open (and if needed create) the archive worksheet, once per process."""
        if self._worksheet is not None:
            return self._worksheet

        spreadsheet = self._spreadsheet()
        try:
            worksheet = spreadsheet.worksheet(self.config.worksheet_name)
        except Exception:  # noqa: BLE001 - gspread raises WorksheetNotFound
            log.info("Creating worksheet %r", self.config.worksheet_name)
            worksheet = spreadsheet.add_worksheet(
                title=self.config.worksheet_name, rows=1000, cols=len(HEADER)
            )

        self._ensure_header(worksheet)
        self._worksheet = worksheet
        return worksheet

    def _ensure_header(self, worksheet) -> None:
        existing = worksheet.row_values(1)
        if existing == HEADER:
            return
        if not any(existing):
            worksheet.update(values=[HEADER], range_name="A1")
            try:
                worksheet.freeze(rows=1)
                worksheet.format(
                    f"A1:{chr(ord('A') + len(HEADER) - 1)}1",
                    {"textFormat": {"bold": True}},
                )
            except Exception:  # noqa: BLE001 - cosmetic only
                log.debug("Header formatting skipped", exc_info=True)
            return
        log.warning(
            "Worksheet %r has an unexpected header row; appending anyway in column order: %s",
            self.config.worksheet_name,
            ", ".join(HEADER),
        )

    # -- reads / writes ---------------------------------------------------
    def existing_keys(self) -> set[str]:
        """Announcement IDs already in the sheet, used to reconcile lost state."""
        values = self.worksheet().col_values(ID_COLUMN)
        return {v.strip() for v in values[1:] if v and v.strip()}

    def read_watchlist(self) -> set[str]:
        """Tickers from the Watchlist tab, uppercased.

        An empty set means "watch everything" -- a missing or blank tab must
        never be read as "watch nothing", which would silently empty the brief.
        """
        try:
            worksheet = self._spreadsheet().worksheet(self.config.watchlist_worksheet)
        except Exception:  # noqa: BLE001 - gspread raises WorksheetNotFound
            log.info("No %r tab found; watching every company",
                     self.config.watchlist_worksheet)
            return set()

        values = worksheet.col_values(1)
        tickers = {
            v.strip().upper()
            for v in values
            if v and v.strip() and v.strip().lower() not in {"ticker", "symbol", "watchlist"}
        }
        log.info("Watchlist has %s ticker(s)", len(tickers))
        return tickers

    def write_focus(self, rows: Sequence[Sequence[str]], subtitle: str = "") -> int:
        """Replace the Focus tab with today's brief."""
        spreadsheet = self._spreadsheet()
        try:
            worksheet = spreadsheet.worksheet(self.config.focus_worksheet)
        except Exception:  # noqa: BLE001 - gspread raises WorksheetNotFound
            log.info("Creating worksheet %r", self.config.focus_worksheet)
            worksheet = spreadsheet.add_worksheet(
                title=self.config.focus_worksheet, rows=200, cols=len(FOCUS_HEADER)
            )

        worksheet.clear()
        body = [FOCUS_HEADER, *[list(r) for r in rows]]
        if subtitle:
            body.append([])
            body.append([subtitle])
        worksheet.update(values=body, range_name="A1")

        try:
            worksheet.freeze(rows=1)
            worksheet.format(
                f"A1:{chr(ord('A') + len(FOCUS_HEADER) - 1)}1",
                {"textFormat": {"bold": True}},
            )
        except Exception:  # noqa: BLE001 - cosmetic only
            log.debug("Focus formatting skipped", exc_info=True)
        return len(rows)

    def append(self, announcements: Sequence[Announcement]) -> int:
        """Append rows in chronological order. Returns the number of rows written."""
        if not announcements:
            return 0
        recorded_at = datetime.now(self.config.tz)
        rows = [format_row(a, self.config, recorded_at) for a in announcements]
        self.worksheet().append_rows(
            rows,
            value_input_option="USER_ENTERED",
            insert_data_option="INSERT_ROWS",
            table_range="A1",
        )
        return len(rows)


def render_brief(items) -> str:
    """The brief as it would read on a phone -- used by --dry-run --explain."""
    if not items:
        return "\n(nothing scored highly enough for the brief)"
    width = 64
    lines = ["", "=" * width, "TODAY'S BRIEF", "=" * width]
    for n, item in enumerate(items, start=1):
        when = item.announced_at[11:16] if len(item.announced_at) >= 16 else "--:--"
        lines.append("")
        lines.append(f"{n}. [{item.score}/5 {item.signal}] {item.company} ({item.ticker})  {when}")
        lines.append(f"   {item.plain_english}")
        lines.append(f"   Why: {item.why_it_matters}")
        if item.url:
            lines.append(f"   {item.url}")
    lines.append("")
    lines.append("=" * width)
    return "\n".join(lines)


def render_console(announcements: Iterable[Announcement]) -> str:
    """A readable dump used by --dry-run."""
    lines = []
    for a in announcements:
        when = a.announced_at.strftime("%d-%b-%Y %H:%M:%S") if a.announced_at else "unknown time"
        lines.append(f"[{a.exchange}] {when}  {a.company} ({a.ticker or 'n/a'})")
        lines.append(f"         {a.headline}")
        if a.url:
            lines.append(f"         {a.url}")
    return "\n".join(lines)
