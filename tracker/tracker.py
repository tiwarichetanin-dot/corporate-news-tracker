"""Orchestration: fetch every source, drop duplicates, append to the sheet."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from datetime import date, datetime

from tracker.analyst import Analyst
from tracker.brief import BriefStore
from tracker.config import Config
from tracker.models import Announcement
from tracker import rules
from tracker.sheets import SheetWriter, render_brief, render_console
from tracker.sources import build_sources
from tracker.sources.base import SourceError
from tracker.state import SeenStore

log = logging.getLogger(__name__)


@dataclass
class RunResult:
    fetched: int = 0
    new: int = 0
    written: int = 0
    dropped: int = 0            # binned by the rules as procedural
    off_watchlist: int = 0      # real news, just not about a company being watched
    read: int = 0               # filings the analyst actually read
    focus_rows: int = 0         # rows on the Focus tab afterwards
    per_source: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    announcements: list[Announcement] = field(default_factory=list)

    def summary(self) -> str:
        parts = [f"fetched {self.fetched}", f"new {self.new}", f"written {self.written}"]
        if self.dropped or self.read:
            parts.append(
                f"filtered {self.dropped} noise + {self.off_watchlist} off-list, "
                f"read {self.read}, focus {self.focus_rows}"
            )
        if self.per_source:
            detail = ", ".join(f"{k}={v}" for k, v in self.per_source.items())
            parts.append(f"({detail})")
        if self.errors:
            parts.append(f"errors: {'; '.join(self.errors)}")
        return " | ".join(parts)


class Tracker:
    def __init__(self, config: Config, dry_run: bool = False, fixtures_dir: Path | None = None) -> None:
        self.config = config
        self.dry_run = dry_run
        self.state = SeenStore(config.state_file, config.state_max_keys)
        self.sources = build_sources(config)
        if fixtures_dir is not None:
            for source in self.sources:
                source.use_fixture(fixtures_dir / f"{source.name}_sample.json")
        self.writer: SheetWriter | None = None
        if not dry_run:
            config.validate_for_sheets()
            self.writer = SheetWriter(config)
        self._reconciled = False

        self.analyst = Analyst(config)
        self.brief = BriefStore(Path(config.state_file).parent / "brief.json")
        self._watchlist: set[str] | None = None
        self.explain = not dry_run   # dry runs stay free unless asked otherwise

    def reconcile_with_sheet(self) -> int:
        """Seed the local state from the IDs already in the sheet.

        Runs once per process. Without it, a fresh checkout (a CI runner, a
        rebuilt container) would re-append everything the sheet already holds.
        """
        if self._reconciled or self.writer is None:
            return 0
        self._reconciled = True
        try:
            keys = self.writer.existing_keys()
        except Exception as exc:  # noqa: BLE001 - never let reconciliation abort a run
            log.warning("Could not read existing sheet rows (%s); relying on the state file", exc)
            return 0
        added = self.state.add_many(keys)
        if added:
            log.info("Seeded %s announcement id(s) from the existing sheet", added)
        return added

    def collect(self) -> tuple[list[Announcement], dict[str, int], list[str]]:
        collected: list[Announcement] = []
        counts: dict[str, int] = {}
        errors: list[str] = []
        for source in self.sources:
            try:
                items = source.fetch()
            except SourceError as exc:
                # One exchange being down must not stop the other from reporting.
                log.error("%s fetch failed: %s", source.exchange, exc)
                errors.append(f"{source.exchange}: {exc}")
                counts[source.exchange] = 0
                continue
            except Exception as exc:  # noqa: BLE001 - defensive: parsing surprises
                log.exception("%s fetch raised", source.exchange)
                errors.append(f"{source.exchange}: {exc}")
                counts[source.exchange] = 0
                continue
            counts[source.exchange] = len(items)
            collected.extend(items)
            log.info("%s returned %s announcement(s)", source.exchange, len(items))
        return collected, counts, errors

    def watchlist(self) -> set[str]:
        """Tickers being watched. Empty means every company."""
        if self._watchlist is None:
            if self.writer is None:
                self._watchlist = set()
            else:
                try:
                    self._watchlist = self.writer.read_watchlist()
                except Exception as exc:  # noqa: BLE001 - never block a run on this
                    log.warning("Could not read the watchlist (%s); watching everything", exc)
                    self._watchlist = set()
        return self._watchlist

    def shortlist(self, announcements):
        """Apply the free filters. Returns (survivors_with_events, dropped, off_list)."""
        kept, judge, dropped = rules.partition(announcements)
        survivors = kept + judge

        watching = self.watchlist()
        if watching:
            on_list = [(a, v) for a, v in survivors if a.ticker.upper() in watching]
            off_list = len(survivors) - len(on_list)
            survivors = on_list
        else:
            off_list = 0

        return survivors, len(dropped), off_list

    def build_brief(self, fresh: list[Announcement], result: RunResult) -> None:
        """Filter, read, and rewrite the Focus tab."""
        survivors, dropped, off_list = self.shortlist(fresh)
        result.dropped, result.off_watchlist = dropped, off_list
        log.info(
            "%s new -> %s after rules and watchlist (%s procedural, %s off-list)",
            len(fresh), len(survivors), dropped, off_list,
        )

        if survivors and self.explain and self.analyst.available:
            analyses = self.analyst.analyse([a for a, _ in survivors])
            result.read = len(analyses)
            for announcement, verdict in survivors:
                analysis = analyses.get(announcement.key)
                if analysis is not None:
                    self.brief.add(announcement, analysis, verdict.event)
            if analyses:
                self.brief.save()
        elif survivors and not self.analyst.available:
            log.warning(
                "%s filing(s) need reading but ANTHROPIC_API_KEY is not set", len(survivors)
            )

        if self.writer is not None:
            result.focus_rows = self._write_focus()
        elif self.explain:
            # Dry run: there is no sheet to write to, so show the brief here.
            day = self.brief.latest_day()
            if day is not None:
                top = self.brief.top_for(
                    day, self.config.focus_size, self.config.min_focus_score
                )
                print(render_brief(top))
                result.focus_rows = len(top)

    def _write_focus(self) -> int:
        # Follow the data, not the machine clock -- see BriefStore.latest_day.
        today = self.brief.latest_day() or datetime.now(self.config.tz).date()
        top = self.brief.top_for(today, self.config.focus_size, self.config.min_focus_score)
        rows = []
        for n, item in enumerate(top, start=1):
            when = item.announced_at[11:19] if len(item.announced_at) >= 19 else ""
            rows.append([
                n, item.score, item.signal.title(), item.company, item.ticker,
                item.plain_english, item.why_it_matters, item.event, when, item.url,
            ])

        seen_today = self.brief.count_for(today)
        subtitle = (
            f"{len(rows)} shown of {seen_today} filing(s) read today. "
            f"Everything else is on the {self.config.worksheet_name} tab."
        )
        assert self.writer is not None
        self.writer.write_focus(rows, subtitle)
        return len(rows)

    def run_once(self) -> RunResult:
        self.reconcile_with_sheet()
        collected, counts, errors = self.collect()

        fresh = self.state.filter_new(collected)
        fresh.sort(key=lambda a: (a.sort_value(), a.exchange, a.company))

        result = RunResult(
            fetched=len(collected),
            new=len(fresh),
            per_source=counts,
            errors=errors,
            announcements=fresh,
        )

        if not fresh:
            log.info("No new announcements")
            return result

        if self.dry_run:
            print(render_console(fresh))
            log.info("Dry run: %s new announcement(s) not written", len(fresh))
            self.build_brief(fresh, result)
            return result

        assert self.writer is not None
        result.written = self.writer.append(fresh)
        for announcement in fresh:
            self.state.add(announcement.key)
        self.state.save()
        log.info("Appended %s row(s) to the archive", result.written)

        self.build_brief(fresh, result)
        return result
