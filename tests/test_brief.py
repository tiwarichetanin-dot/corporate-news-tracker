from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from tracker.analyst import Analysis
from tracker.brief import BriefStore
from tracker.models import Announcement

IST = ZoneInfo("Asia/Kolkata")
TODAY = date(2026, 8, 24)


def _ann(key_id, hours=12, company="Acme Ltd"):
    return Announcement(
        "NSE", key_id, company, "ACME", "Acquisition", "", "",
        datetime(2026, 8, 24, hours, 30, tzinfo=IST), "https://x/y.pdf",
    )


def _analysis(score, text="Acme bought a factory."):
    return Analysis(text, "It makes them bigger.", score, "positive")


def test_a_scored_filing_survives_a_restart(tmp_path):
    path = tmp_path / "brief.json"
    store = BriefStore(path)
    store.add(_ann("1"), _analysis(4), "Acquisition")
    store.save(today=TODAY)

    reloaded = BriefStore(path)

    assert len(reloaded) == 1
    assert reloaded.top_for(TODAY, 10, 3)[0].plain_english == "Acme bought a factory."


def test_the_brief_builds_up_across_runs(tmp_path):
    """Each run only sees new filings, so the store must accumulate the day."""
    path = tmp_path / "brief.json"

    first = BriefStore(path)
    first.add(_ann("1", hours=10), _analysis(4), "Acquisition")
    first.save(today=TODAY)

    second = BriefStore(path)
    second.add(_ann("2", hours=14), _analysis(5), "Insolvency")
    second.save(today=TODAY)

    assert len(BriefStore(path).top_for(TODAY, 10, 3)) == 2


def test_top_is_ordered_by_score_then_recency(tmp_path):
    store = BriefStore(tmp_path / "brief.json")
    store.add(_ann("low", hours=9), _analysis(3), "a")
    store.add(_ann("high-early", hours=9), _analysis(5), "b")
    store.add(_ann("high-late", hours=21), _analysis(5), "c")

    top = store.top_for(TODAY, 10, 3)

    assert [i.score for i in top] == [5, 5, 3]
    assert top[0].key.endswith("high-late")     # newest of the two fives


def test_filings_below_the_threshold_are_left_out(tmp_path):
    store = BriefStore(tmp_path / "brief.json")
    store.add(_ann("dull"), _analysis(2), "a")
    store.add(_ann("real"), _analysis(4), "b")

    assert [i.score for i in store.top_for(TODAY, 10, min_score=3)] == [4]


def test_the_brief_is_capped(tmp_path):
    store = BriefStore(tmp_path / "brief.json")
    for i in range(20):
        store.add(_ann(str(i)), _analysis(4), "a")

    assert len(store.top_for(TODAY, 6, 3)) == 6


def test_only_todays_filings_appear(tmp_path):
    store = BriefStore(tmp_path / "brief.json")
    store.add(_ann("today"), _analysis(5), "a")
    yesterday = Announcement(
        "NSE", "old", "Old Ltd", "OLD", "Acquisition", "", "",
        datetime(2026, 8, 23, 15, 0, tzinfo=IST), "",
    )
    store.add(yesterday, _analysis(5), "a")

    assert [i.company for i in store.top_for(TODAY, 10, 3)] == ["Acme Ltd"]
    assert store.count_for(TODAY) == 1


def test_old_days_are_pruned_on_save(tmp_path):
    path = tmp_path / "brief.json"
    store = BriefStore(path, keep_days=2)
    stale = Announcement(
        "NSE", "stale", "Old Ltd", "OLD", "Acquisition", "", "",
        datetime(2026, 8, 1, 12, 0, tzinfo=IST), "",
    )
    store.add(stale, _analysis(5), "a")
    store.add(_ann("fresh"), _analysis(5), "a")

    store.prune(today=TODAY)

    assert len(store) == 1


def test_a_corrupt_brief_file_does_not_crash_the_run(tmp_path):
    path = tmp_path / "brief.json"
    path.write_text("{not json")

    store = BriefStore(path)

    assert len(store) == 0
    store.add(_ann("1"), _analysis(4), "a")
    store.save(today=TODAY)
    assert len(BriefStore(path)) == 1


def test_rows_from_an_older_shape_are_skipped_not_fatal(tmp_path):
    path = tmp_path / "brief.json"
    path.write_text('{"filings": [{"key": "x", "unexpected_field": 1}]}')

    assert len(BriefStore(path)) == 0
