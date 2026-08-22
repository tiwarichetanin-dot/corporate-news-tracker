from pathlib import Path

import pytest

from tracker.sources.base import SourceError
from tracker.tracker import Tracker

FIXTURES = Path(__file__).parent / "fixtures"


class FakeWriter:
    """Stands in for the Google Sheet."""

    def __init__(self, existing=None, fail_on_read=False):
        self.rows = []
        self.existing = set(existing or [])
        self.fail_on_read = fail_on_read

    def existing_keys(self):
        if self.fail_on_read:
            raise RuntimeError("sheet unavailable")
        return set(self.existing)

    def append(self, announcements):
        self.rows.extend(announcements)
        return len(announcements)


def make_tracker(config, writer=None, dry_run=False):
    tracker = Tracker(config, dry_run=True, fixtures_dir=FIXTURES)
    if writer is not None:
        tracker.writer = writer
        tracker.dry_run = dry_run
    return tracker


def test_run_writes_every_announcement_once(config):
    writer = FakeWriter()
    tracker = make_tracker(config, writer)

    first = tracker.run_once()
    assert first.fetched == 5          # 3 NSE + 2 BSE fixture rows
    assert first.new == 5
    assert first.written == 5
    assert first.per_source == {"NSE": 3, "BSE": 2}
    assert not first.errors

    second = tracker.run_once()
    assert second.fetched == 5
    assert second.new == 0
    assert second.written == 0
    assert len(writer.rows) == 5


def test_state_survives_a_restart_so_rows_are_not_duplicated(config):
    writer = FakeWriter()
    make_tracker(config, writer).run_once()

    fresh_process = make_tracker(config, FakeWriter())
    assert fresh_process.run_once().new == 0


def test_rows_already_in_the_sheet_are_not_appended_again(config):
    writer = FakeWriter(existing={"NSE:1180921", "BSE:3f2b1a90-77c1-4b0e-9a11-6c2f8de41111"})
    tracker = make_tracker(config, writer)

    result = tracker.run_once()

    assert result.new == 3
    assert {a.key for a in writer.rows}.isdisjoint(writer.existing)


def test_an_unreadable_sheet_falls_back_to_the_state_file(config):
    tracker = make_tracker(config, FakeWriter(fail_on_read=True))

    result = tracker.run_once()

    assert result.written == 5


def test_rows_are_appended_oldest_first(config):
    writer = FakeWriter()
    make_tracker(config, writer).run_once()

    stamps = [a.announced_at for a in writer.rows]
    assert stamps == sorted(stamps)


def test_one_failing_exchange_does_not_block_the_other(config, monkeypatch):
    writer = FakeWriter()
    tracker = make_tracker(config, writer)
    nse = tracker.sources[0]
    monkeypatch.setattr(nse, "fetch", lambda: (_ for _ in ()).throw(SourceError("NSE down")))

    result = tracker.run_once()

    assert result.errors and "NSE down" in result.errors[0]
    assert result.written == 2                     # the BSE rows still land
    assert {a.exchange for a in writer.rows} == {"BSE"}


def test_dry_run_touches_neither_the_sheet_nor_the_state(config, capsys):
    tracker = Tracker(config, dry_run=True, fixtures_dir=FIXTURES)

    result = tracker.run_once()

    assert result.new == 5
    assert result.written == 0
    assert "Reliance Industries" in capsys.readouterr().out
    assert not Path(config.state_file).exists()
