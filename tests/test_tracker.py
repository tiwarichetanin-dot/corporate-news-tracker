from pathlib import Path

import pytest

from tracker.sources.base import SourceError
from tracker.tracker import Tracker

FIXTURES = Path(__file__).parent / "fixtures"


class FakeWriter:
    """Stands in for the Google Sheet."""

    def __init__(self, existing=None, fail_on_read=False, watchlist=None):
        self.rows = []
        self.existing = set(existing or [])
        self.fail_on_read = fail_on_read
        self.watchlist = set(watchlist or ())
        self.focus_rows = None
        self.focus_subtitle = ""

    def existing_keys(self):
        if self.fail_on_read:
            raise RuntimeError("sheet unavailable")
        return set(self.existing)

    def append(self, announcements):
        self.rows.extend(announcements)
        return len(announcements)

    def read_watchlist(self):
        return set(self.watchlist)

    def write_focus(self, rows, subtitle=""):
        self.focus_rows = [list(r) for r in rows]
        self.focus_subtitle = subtitle
        return len(rows)


def make_tracker(config, writer=None, dry_run=False):
    config.sources = ("nse", "bse")      # the default is NSE only; these test both
    tracker = Tracker(config, dry_run=True, fixtures_dir=FIXTURES)
    if writer is not None:
        tracker.writer = writer
        tracker.dry_run = dry_run
        # `explain` is derived from dry_run at construction, so it has to be
        # brought back in step when the test flips dry_run afterwards.
        tracker.explain = not dry_run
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
    config.sources = ("nse", "bse")
    tracker = Tracker(config, dry_run=True, fixtures_dir=FIXTURES)

    result = tracker.run_once()

    assert result.new == 5
    assert result.written == 0
    assert "Reliance Industries" in capsys.readouterr().out
    assert not Path(config.state_file).exists()


# -- filtering, reading, and the Focus tab ---------------------------------

class FakeAnalyst:
    """Returns a canned score for everything it is given."""

    available = True

    def __init__(self, score=4):
        self.score = score
        self.seen = []

    def analyse(self, announcements):
        from tracker.analyst import Analysis
        self.seen.extend(announcements)
        return {
            a.key: Analysis(f"{a.company} did something.", "Because.", self.score, "positive")
            for a in announcements
        }


def test_procedural_filings_never_reach_the_paid_layer(config):
    """The rules exist to keep noise away from the analyst; prove they do."""
    writer = FakeWriter()
    tracker = make_tracker(config, writer)
    analyst = FakeAnalyst()
    tracker.analyst = analyst

    tracker.run_once()

    labels = {a.headline for a in analyst.seen}
    assert "Copy of Newspaper Publication" not in labels
    assert "Acquisition" in labels


def test_the_watchlist_narrows_what_gets_read(config):
    writer = FakeWriter(watchlist={"RELIANCE"})
    tracker = make_tracker(config, writer)
    analyst = FakeAnalyst()
    tracker.analyst = analyst

    result = tracker.run_once()

    assert {a.ticker for a in analyst.seen} == {"RELIANCE"}
    assert result.off_watchlist > 0
    assert result.written == 5          # the archive still keeps everything


def test_an_empty_watchlist_means_watch_everything(config):
    writer = FakeWriter(watchlist=set())
    tracker = make_tracker(config, writer)
    analyst = FakeAnalyst()
    tracker.analyst = analyst

    result = tracker.run_once()

    assert result.off_watchlist == 0
    assert len(analyst.seen) > 1


def test_the_focus_tab_is_written_with_the_scored_filings(config):
    writer = FakeWriter()
    tracker = make_tracker(config, writer)
    tracker.analyst = FakeAnalyst(score=5)

    result = tracker.run_once()

    assert writer.focus_rows is not None
    assert result.focus_rows == len(writer.focus_rows)
    first = writer.focus_rows[0]
    assert first[0] == 1                 # rank
    assert first[1] == 5                 # score
    assert "did something" in first[5]   # the plain-English sentence
    assert "tab" in writer.focus_subtitle


def test_low_scoring_filings_are_kept_out_of_the_brief(config):
    config.min_focus_score = 4
    writer = FakeWriter()
    tracker = make_tracker(config, writer)
    tracker.analyst = FakeAnalyst(score=2)

    result = tracker.run_once()

    assert result.focus_rows == 0
    assert result.written == 5           # still archived, just not briefed


def test_the_brief_is_capped_at_the_configured_size(config):
    config.focus_size = 2
    writer = FakeWriter()
    tracker = make_tracker(config, writer)
    tracker.analyst = FakeAnalyst(score=5)

    assert tracker.run_once().focus_rows <= 2


def test_without_an_api_key_the_run_still_archives_and_does_not_crash(config):
    writer = FakeWriter()
    tracker = make_tracker(config, writer)   # real Analyst, no key configured

    result = tracker.run_once()

    assert result.written == 5
    assert result.read == 0
    assert result.focus_rows == 0


def test_an_unreadable_watchlist_falls_back_to_watching_everything(config):
    class Grumpy(FakeWriter):
        def read_watchlist(self):
            raise RuntimeError("tab unavailable")

    tracker = make_tracker(config, Grumpy())
    analyst = FakeAnalyst()
    tracker.analyst = analyst

    result = tracker.run_once()

    assert result.off_watchlist == 0
    assert len(analyst.seen) > 0
