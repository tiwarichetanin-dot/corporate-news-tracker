"""The rules are checked against event labels seen in real NSE responses."""

from tracker.models import Announcement
from tracker.rules import DROP, JUDGE, KEEP, classify, drop_summary, partition


def _ann(headline, category=""):
    return Announcement("NSE", headline, "Acme Ltd", "ACME", headline, category, "", None, "")


# -- events that are material on their own --------------------------------

def test_material_events_are_kept():
    for headline in [
        "Acquisition",
        "Bagging/Receiving of orders/contracts",
        "Corporate Insolvency Resolution Process",
        "Outcome of Board Meeting",
        "Change in Management",
        "Change in Directors/ Key Managerial Personnel",
        "Spurt in Volume",
        "Action(s) taken or orders passed",
        "Credit Rating",
        "Scheme of Arrangement",
    ]:
        assert classify(headline).decision == KEEP, headline


def test_kept_events_carry_a_readable_event_name():
    assert classify("Bagging/Receiving of orders/contracts").event == "Order or contract win"
    assert classify("Corporate Insolvency Resolution Process").event == "Insolvency proceedings"


# -- procedural noise ------------------------------------------------------

def test_procedural_filings_are_dropped():
    for headline in [
        "Copy of Newspaper Publication",
        "ESOP/ESOS/ESPS",
        "Shareholders meeting",
        "Analysts/Institutional Investor Meet/Con. Call Updates",
        "Trading Window",
        "Amendment to AOA/MOA",
        "Reconciliation of Share Capital Audit Report",
    ]:
        assert classify(headline).decision == DROP, headline


def test_a_dropped_filing_explains_itself_in_plain_words():
    verdict = classify("Copy of Newspaper Publication")
    assert verdict.reason == "A legal notice printed in a newspaper"
    assert not verdict.survives


# -- ambiguous wording goes to the reader ----------------------------------

def test_vague_labels_are_sent_to_be_read():
    for headline in [
        "Press Release",
        "General Updates",
        "Clarification",
        "Investor Presentation",
        "Board Meeting Intimation",
    ]:
        assert classify(headline).decision == JUDGE, headline


def test_unknown_event_types_are_read_never_binned():
    """Exchanges add event types; an unrecognised one must not vanish."""
    verdict = classify("Some Entirely New Regulation 47 Filing Type")

    assert verdict.decision == JUDGE
    assert verdict.event == "Unrecognised"


# -- precedence ------------------------------------------------------------

def test_material_wording_beats_procedural_wording():
    """A newspaper ad about an acquisition is still an acquisition."""
    assert classify("Copy of Newspaper Publication - Acquisition").decision == KEEP


def test_results_outrank_a_meeting_notice():
    assert classify("Outcome of Board Meeting - Financial Results").decision == KEEP


def test_the_category_field_is_used_when_the_headline_is_uninformative():
    verdict = classify("Intimation", category="Corporate Insolvency Resolution Process")

    assert verdict.decision == KEEP


def test_classification_ignores_case_and_spacing():
    assert classify("  ACQUISITION  ").decision == KEEP
    assert classify("copy   of\nnewspaper publication").decision == DROP


# -- partitioning ----------------------------------------------------------

def test_partition_splits_a_realistic_batch():
    batch = [
        _ann("Acquisition"),
        _ann("Bagging/Receiving of orders/contracts"),
        _ann("Copy of Newspaper Publication"),
        _ann("Copy of Newspaper Publication"),
        _ann("ESOP/ESOS/ESPS"),
        _ann("Press Release"),
    ]

    kept, judge, dropped = partition(batch)

    assert len(kept) == 2
    assert len(judge) == 1
    assert len(dropped) == 3
    assert all(v.survives for _, v in kept + judge)


def test_drop_summary_counts_reasons_commonest_first():
    _, _, dropped = partition([
        _ann("Copy of Newspaper Publication"),
        _ann("Copy of Newspaper Publication"),
        _ann("ESOP/ESOS/ESPS"),
    ])

    summary = drop_summary(dropped)

    assert list(summary) == [
        "A legal notice printed in a newspaper",
        "Routine staff share allotment",
    ]
    assert summary["A legal notice printed in a newspaper"] == 2
