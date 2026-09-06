"""Command-line entry point."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import time
from pathlib import Path

from tracker import __version__
from tracker.config import Config, ConfigError, load_env_file
from tracker.tracker import Tracker

log = logging.getLogger("tracker")

_stop = False


def _handle_signal(signum, _frame) -> None:
    global _stop
    _stop = True
    log.info("Received signal %s; finishing up and exiting", signum)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tracker",
        description="Check NSE and BSE for new corporate announcements and append them to a Google Sheet.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--loop",
        action="store_true",
        help="Keep running, checking on the configured interval (default: every 30 minutes).",
    )
    parser.add_argument(
        "--interval-minutes",
        type=int,
        default=None,
        help="Override the check interval used by --loop.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch and print new announcements without touching the sheet or the state file.",
    )
    parser.add_argument(
        "--source",
        action="append",
        choices=["nse", "bse"],
        help="Which exchange to check (repeatable). Defaults to NSE.",
    )
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=None,
        help="How many days back to fetch (default: 2).",
    )
    parser.add_argument(
        "--fixtures",
        type=Path,
        default=None,
        help="Read recorded payloads from this directory instead of calling the exchanges "
             "(use tests/fixtures to verify the pipeline offline).",
    )
    parser.add_argument(
        "--explain",
        action="store_true",
        help="Run the reading layer even on a dry run. Costs money; use --max-analyse to cap it.",
    )
    parser.add_argument(
        "--max-analyse",
        type=int,
        default=None,
        help="Read at most this many filings this run (default 60). Use a small number to test.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Debug logging.")
    return parser


def configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def _apply_overrides(config: Config, args: argparse.Namespace) -> Config:
    if args.source:
        config.sources = tuple(dict.fromkeys(args.source))
    if args.interval_minutes is not None:
        config.interval_minutes = args.interval_minutes
    if args.lookback_days is not None:
        config.lookback_days = args.lookback_days
    if args.max_analyse is not None:
        config.max_to_analyse = args.max_analyse
    return config


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging(args.verbose)
    load_env_file()          # secrets come from .env, never from the code

    try:
        config = _apply_overrides(Config.from_env(), args)
        tracker = Tracker(config, dry_run=args.dry_run, fixtures_dir=args.fixtures)
        if args.explain:
            tracker.explain = True
    except ConfigError as exc:
        log.error("%s", exc)
        return 2

    if not args.loop:
        return _run_once(tracker)

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)
    interval = config.interval_minutes * 60
    log.info("Watching NSE/BSE every %s minute(s). Ctrl-C to stop.", config.interval_minutes)

    consecutive_failures = 0
    while not _stop:
        started = time.monotonic()
        try:
            result = tracker.run_once()
            consecutive_failures = 0 if not result.errors else consecutive_failures + 1
        except Exception:  # noqa: BLE001 - the loop must survive a bad cycle
            log.exception("Check failed; will try again next interval")
            consecutive_failures += 1

        # Back off (up to 4x) when the exchanges keep failing, then recover.
        backoff = min(2 ** min(consecutive_failures, 2), 4) if consecutive_failures else 1
        sleep_for = max(interval * backoff - (time.monotonic() - started), 5)
        if consecutive_failures:
            log.warning("%s consecutive failing check(s); next attempt in %.0fs", consecutive_failures, sleep_for)
        _sleep_interruptibly(sleep_for)
    return 0


def _run_once(tracker: Tracker) -> int:
    result = tracker.run_once()
    log.info("Done: %s", result.summary())
    # Partial failure is worth a non-zero exit so cron/CI surfaces it.
    return 1 if result.errors else 0


def _sleep_interruptibly(seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while not _stop and time.monotonic() < deadline:
        time.sleep(min(1.0, deadline - time.monotonic()))


if __name__ == "__main__":
    sys.exit(main())
