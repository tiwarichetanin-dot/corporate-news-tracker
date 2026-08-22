"""Orchestration: fetch every source, drop duplicates, append to the sheet."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from tracker.config import Config
from tracker.models import Announcement
from tracker.sheets import SheetWriter, render_console
from tracker.sources import build_sources
from tracker.sources.base import SourceError
from tracker.state import SeenStore

log = logging.getLogger(__name__)


@dataclass
class RunResult:
    fetched: int = 0
    new: int = 0
    written: int = 0
    per_source: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    announcements: list[Announcement] = field(default_factory=list)

    def summary(self) -> str:
        parts = [f"fetched {self.fetched}", f"new {self.new}", f"written {self.written}"]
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
            return result

        assert self.writer is not None
        result.written = self.writer.append(fresh)
        for announcement in fresh:
            self.state.add(announcement.key)
        self.state.save()
        log.info("Appended %s row(s) to the sheet", result.written)
        return result
