"""Environment-driven configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

DEFAULT_TIMEZONE = "Asia/Kolkata"


def load_env_file(path: str | Path = ".env") -> None:
    """Read secrets from a .env file into the environment.

    Keeps credentials out of both the code and the shell session, so a
    scheduled run has them without anyone typing them in first.
    """
    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover - dependency guard
        return
    load_dotenv(path, override=False)


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from exc


class ConfigError(RuntimeError):
    """Raised when the environment is not usable."""


@dataclass
class Config:
    spreadsheet_id: str = ""
    spreadsheet_url: str = ""
    worksheet_name: str = "Announcements"
    service_account_file: str = ""
    service_account_json: str = ""
    sources: tuple[str, ...] = ("nse",)
    interval_minutes: int = 30
    lookback_days: int = 2
    max_detail_chars: int = 500
    request_timeout: int = 30
    state_file: str = ".state/seen.json"
    state_max_keys: int = 20000
    timezone_name: str = DEFAULT_TIMEZONE
    tz: ZoneInfo = field(default_factory=lambda: ZoneInfo(DEFAULT_TIMEZONE))

    # -- the reading layer --
    anthropic_api_key: str = ""
    model: str = "claude-opus-5"
    analysis_batch_size: int = 12
    max_to_analyse: int = 60          # a hard ceiling on spend per run
    focus_size: int = 10              # rows shown on the Focus tab
    min_focus_score: int = 3          # below this, it is not worth your evening
    watchlist_worksheet: str = "Watchlist"
    focus_worksheet: str = "Focus"

    @classmethod
    def from_env(cls) -> "Config":
        tz_name = _env("TRACKER_TIMEZONE", DEFAULT_TIMEZONE)
        try:
            tz = ZoneInfo(tz_name)
        except Exception as exc:  # noqa: BLE001 - surface a clear config error
            raise ConfigError(
                f"Unknown timezone {tz_name!r}. On Windows this usually means the timezone "
                "database is missing rather than the name being wrong -- install it with: "
                "python -m pip install tzdata"
            ) from exc

        raw_sources = _env("TRACKER_SOURCES", "nse").lower()
        sources = tuple(s.strip() for s in raw_sources.split(",") if s.strip())
        unknown = [s for s in sources if s not in {"nse", "bse"}]
        if unknown:
            raise ConfigError(f"Unknown source(s) in TRACKER_SOURCES: {', '.join(unknown)}")
        if not sources:
            raise ConfigError("TRACKER_SOURCES resolved to an empty list")

        return cls(
            spreadsheet_id=_env("GOOGLE_SHEETS_ID"),
            spreadsheet_url=_env("GOOGLE_SHEETS_URL"),
            worksheet_name=_env("GOOGLE_SHEETS_WORKSHEET", "Announcements"),
            service_account_file=_env("GOOGLE_SERVICE_ACCOUNT_FILE"),
            service_account_json=_env("GOOGLE_SERVICE_ACCOUNT_JSON"),
            sources=sources,
            interval_minutes=_env_int("TRACKER_INTERVAL_MINUTES", 30),
            lookback_days=_env_int("TRACKER_LOOKBACK_DAYS", 2),
            max_detail_chars=_env_int("TRACKER_MAX_DETAIL_CHARS", 500),
            request_timeout=_env_int("TRACKER_REQUEST_TIMEOUT", 30),
            state_file=_env("TRACKER_STATE_FILE", ".state/seen.json"),
            state_max_keys=_env_int("TRACKER_STATE_MAX_KEYS", 20000),
            timezone_name=tz_name,
            tz=tz,
            anthropic_api_key=_env("ANTHROPIC_API_KEY"),
            model=_env("TRACKER_MODEL", "claude-opus-5"),
            analysis_batch_size=_env_int("TRACKER_ANALYSIS_BATCH_SIZE", 12),
            max_to_analyse=_env_int("TRACKER_MAX_TO_ANALYSE", 60),
            focus_size=_env_int("TRACKER_FOCUS_SIZE", 10),
            min_focus_score=_env_int("TRACKER_MIN_FOCUS_SCORE", 3),
            watchlist_worksheet=_env("GOOGLE_SHEETS_WATCHLIST", "Watchlist"),
            focus_worksheet=_env("GOOGLE_SHEETS_FOCUS", "Focus"),
        )

    def validate_for_sheets(self) -> None:
        """Check the settings needed to actually write to Google Sheets."""
        if not self.spreadsheet_id and not self.spreadsheet_url:
            raise ConfigError(
                "Set GOOGLE_SHEETS_ID (or GOOGLE_SHEETS_URL) to the target spreadsheet. "
                "Use --dry-run to test without writing."
            )
        if not self.service_account_file and not self.service_account_json:
            raise ConfigError(
                "Set GOOGLE_SERVICE_ACCOUNT_FILE (path to the service-account key) or "
                "GOOGLE_SERVICE_ACCOUNT_JSON (the key contents). Use --dry-run to test without writing."
            )
        if self.service_account_file and not self.service_account_json:
            if not os.path.exists(self.service_account_file):
                raise ConfigError(
                    f"GOOGLE_SERVICE_ACCOUNT_FILE points at a missing file: {self.service_account_file}"
                )
        if self.interval_minutes < 1:
            raise ConfigError("TRACKER_INTERVAL_MINUTES must be at least 1")
