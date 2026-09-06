"""Keep the day's scored filings so the brief builds up across runs.

The tracker runs every half hour and only ever reads filings it has not seen
before. Without somewhere to keep them, the Focus tab would show whatever
arrived in the last thirty minutes rather than what mattered today. This holds
the scored items on disk, prunes old days, and answers the only question the
brief actually asks: what were today's most material filings?
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from tracker.analyst import Analysis
from tracker.models import Announcement

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ScoredFiling:
    """One filing, plus what the reader made of it. Flat, so it stores as JSON."""

    key: str
    day: str                # ISO date, used for pruning and for "today"
    announced_at: str       # ISO timestamp, or "" when the exchange gave none
    company: str
    ticker: str
    event: str              # the rule's event name, e.g. "Order or contract win"
    headline: str           # the exchange's own label
    url: str
    plain_english: str
    why_it_matters: str
    score: int
    signal: str

    def sort_key(self) -> tuple:
        """Sorted with ``reverse=True``: highest score first, then most recent."""
        return (self.score, self.announced_at or "")


class BriefStore:
    """A small JSON-backed record of scored filings, pruned to recent days."""

    def __init__(self, path: str | Path, keep_days: int = 7) -> None:
        self.path = Path(path)
        self.keep_days = keep_days
        self._items: dict[str, ScoredFiling] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("Could not read %s (%s); starting a fresh brief", self.path, exc)
            return
        for row in raw.get("filings", []):
            try:
                item = ScoredFiling(**row)
            except TypeError:
                continue  # a row from an older shape; skip rather than crash
            self._items[item.key] = item

    def __len__(self) -> int:
        return len(self._items)

    def add(
        self,
        announcement: Announcement,
        analysis: Analysis,
        event: str,
        today: date | None = None,
    ) -> None:
        when = announcement.announced_at
        day = (when.date() if when else (today or date.today())).isoformat()
        self._items[announcement.key] = ScoredFiling(
            key=announcement.key,
            day=day,
            announced_at=when.isoformat() if when else "",
            company=announcement.company,
            ticker=announcement.ticker,
            event=event,
            headline=announcement.headline,
            url=announcement.url,
            plain_english=analysis.plain_english,
            why_it_matters=analysis.why_it_matters,
            score=analysis.score,
            signal=analysis.signal,
        )

    def top_for(self, day: date, limit: int, min_score: int) -> list[ScoredFiling]:
        """The day's most material filings, best first."""
        wanted = day.isoformat()
        todays = [i for i in self._items.values() if i.day == wanted and i.score >= min_score]
        todays.sort(key=lambda i: i.sort_key(), reverse=True)
        return todays[:limit]

    def latest_day(self) -> date | None:
        """The most recent day holding any scored filing.

        The brief follows the data rather than the machine clock. Filings are
        stamped in IST; a laptop in another timezone can be on a different
        calendar day, and asking it for "today" would empty the brief for
        several hours every evening.
        """
        days = {i.day for i in self._items.values()}
        if not days:
            return None
        return date.fromisoformat(max(days))

    def count_for(self, day: date) -> int:
        wanted = day.isoformat()
        return sum(1 for i in self._items.values() if i.day == wanted)

    def prune(self, today: date | None = None) -> int:
        """Forget days older than ``keep_days``. Returns how many were removed.

        The window is measured from the newest filing held, or from ``today``
        if that is later. Measuring from the machine clock alone would let a
        wrong or differently-zoned system date delete filings that were just
        added -- pruning must never discard what the caller has only now
        written.
        """
        anchor = self.latest_day() or today or date.today()
        cutoff = (anchor - timedelta(days=self.keep_days)).isoformat()
        stale = [k for k, i in self._items.items() if i.day < cutoff]
        for key in stale:
            del self._items[key]
        return len(stale)

    def save(self, today: date | None = None) -> None:
        """Write atomically, so an interrupted run cannot corrupt the file.

        ``today`` is injectable so the pruning is deterministic under test
        rather than depending on the machine clock.
        """
        self.prune(today)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "filings": [asdict(i) for i in self._items.values()],
        }
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False)
            os.replace(tmp, self.path)
        except Exception:
            Path(tmp).unlink(missing_ok=True)
            raise
