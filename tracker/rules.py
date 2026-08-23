"""Decide, without calling anyone, which announcements deserve attention.

NSE's ``desc`` field is a controlled vocabulary, so most filings can be sorted
by their event type alone. That matters for cost as much as for noise: judging
1,400 filings a day with an LLM is roughly twenty times the price of judging
the eighty that survive these rules.

Three verdicts:

``DROP``   procedural filings that are never news on their own.
``KEEP``   events that are material by their nature -- shown without asking.
``JUDGE``  genuinely ambiguous wording ("Press Release") where only reading
           the text decides. These are what the LLM layer is for.

Anything unrecognised becomes ``JUDGE``, never ``DROP``. Exchanges add new
event types regularly, and the cost of paying to read one unnecessary filing
is trivial next to silently binning a real one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

DROP = "drop"
KEEP = "keep"
JUDGE = "judge"

# Matched as substrings against the lowercased event description, most
# specific pattern first -- "board meeting intimation" must be tested before
# "board meeting", and ESOP allotments before allotments generally.

_KEEP_PATTERNS: tuple[tuple[str, str], ...] = (
    ("corporate insolvency", "Insolvency proceedings"),
    ("insolvency", "Insolvency proceedings"),
    ("winding up", "Winding up"),
    ("liquidation", "Liquidation"),
    ("acquisition", "Acquisition"),
    ("amalgamation", "Merger or amalgamation"),
    ("scheme of arrangement", "Scheme of arrangement"),
    ("merger", "Merger or amalgamation"),
    ("demerger", "Demerger"),
    ("open offer", "Open offer"),
    ("delisting", "Delisting"),
    ("buyback", "Buyback"),
    ("buy back", "Buyback"),
    ("bagging", "Order or contract win"),
    ("receiving of orders", "Order or contract win"),
    ("letter of intent", "Order or contract win"),
    ("financial result", "Financial results"),
    ("outcome of board meeting", "Board meeting outcome"),
    ("credit rating", "Credit rating change"),
    ("fund raising", "Fund raising"),
    ("preferential issue", "Fund raising"),
    ("qualified institution", "Fund raising"),
    ("rights issue", "Fund raising"),
    ("change in management", "Management change"),
    ("change in directors", "Management change"),
    ("key managerial personnel", "Management change"),
    ("resignation", "Resignation"),
    ("spurt in volume", "Unusual trading activity"),
    ("price movement", "Unusual trading activity"),
    ("action(s) taken", "Regulatory or court action"),
    ("orders passed", "Regulatory or court action"),
    ("penalty", "Regulatory or court action"),
    ("search and seizure", "Regulatory or court action"),
    ("default", "Payment default"),
    ("one-time settlement", "Debt settlement"),
    ("fire", "Disruption at a facility"),
    ("force majeure", "Disruption at a facility"),
    ("strike", "Disruption at a facility"),
    ("shutdown", "Disruption at a facility"),
    ("fraud", "Alleged fraud"),
    ("dividend", "Dividend"),
    ("bonus issue", "Bonus issue"),
    ("stock split", "Stock split"),
)

_DROP_PATTERNS: tuple[tuple[str, str], ...] = (
    ("newspaper publication", "A legal notice printed in a newspaper"),
    ("newspaper advertisement", "A legal notice printed in a newspaper"),
    ("esop", "Routine staff share allotment"),
    ("esos", "Routine staff share allotment"),
    ("esps", "Routine staff share allotment"),
    ("employee stock option", "Routine staff share allotment"),
    ("trading window", "Compliance clockwork"),
    ("compliance certificate", "Compliance clockwork"),
    ("reconciliation of share capital", "Compliance clockwork"),
    ("certificate under regulation", "Compliance clockwork"),
    ("grievance", "Investor complaint statistics"),
    ("investor complaint", "Investor complaint statistics"),
    ("loss of share certificate", "Share certificate admin"),
    ("duplicate share", "Share certificate admin"),
    ("share transfer", "Share certificate admin"),
    ("shareholders meeting", "Meeting notice, known well in advance"),
    ("postal ballot", "Meeting notice, known well in advance"),
    ("e-voting", "Meeting notice, known well in advance"),
    ("scrutinizer", "Meeting notice, known well in advance"),
    ("scrutiniser", "Meeting notice, known well in advance"),
    ("annual general meeting", "Meeting notice, known well in advance"),
    ("analysts/institutional investor meet", "A meeting is scheduled; nothing said yet"),
    ("investor meet", "A meeting is scheduled; nothing said yet"),
    ("con. call", "A meeting is scheduled; nothing said yet"),
    ("conference call", "A meeting is scheduled; nothing said yet"),
    ("amendment to aoa", "Constitutional document housekeeping"),
    ("amendment to moa", "Constitutional document housekeeping"),
    ("annual report", "Annual report filing"),
    ("record date", "Administrative date notice"),
    ("book closure", "Administrative date notice"),
)

# Ambiguous by design: the label says nothing, so the body has to be read.
_JUDGE_PATTERNS: tuple[str, ...] = (
    "press release",
    "general update",
    "updates",
    "clarification",
    "investor presentation",
    "allotment of securities",
    "allotment",
    "board meeting intimation",
    "arrangements for",
    "intimation",
    "disclosure",
)


@dataclass(frozen=True)
class Verdict:
    """Why an announcement was kept, dropped, or sent on to be read."""

    decision: str          # DROP | KEEP | JUDGE
    event: str             # human-readable event type, e.g. "Order or contract win"
    reason: str            # why, in words a non-technical reader understands

    @property
    def survives(self) -> bool:
        return self.decision != DROP


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def classify(headline: str, category: str = "") -> Verdict:
    """Sort one announcement by its event type alone.

    ``headline`` is the exchange's own event label (NSE ``desc``, BSE
    ``NEWSSUB``). ``category`` is any secondary label, checked as a fallback.
    """
    fields = [f for f in (_normalise(headline), _normalise(category)) if f]

    # Each verdict is tested across every field before the next verdict is
    # considered. Doing it the other way round lets a vague headline settle on
    # JUDGE before the category -- which may name something material -- is ever
    # examined.

    # KEEP outranks DROP: a newspaper ad announcing an acquisition is still an
    # acquisition.
    for pattern, event in _KEEP_PATTERNS:
        if any(pattern in field for field in fields):
            return Verdict(KEEP, event, "Material by its nature")

    for pattern, why in _DROP_PATTERNS:
        if any(pattern in field for field in fields):
            return Verdict(DROP, "Procedural", why)

    for pattern in _JUDGE_PATTERNS:
        if any(pattern in field for field in fields):
            return Verdict(JUDGE, "Needs reading", "The label alone says nothing")

    return Verdict(JUDGE, "Unrecognised", "An event type the rules do not know yet")


def partition(announcements):
    """Split announcements into (kept, to_judge, dropped) with their verdicts.

    Returns three lists of ``(announcement, verdict)`` pairs.
    """
    kept, judge, dropped = [], [], []
    for announcement in announcements:
        verdict = classify(announcement.headline, announcement.category)
        target = {KEEP: kept, JUDGE: judge, DROP: dropped}[verdict.decision]
        target.append((announcement, verdict))
    return kept, judge, dropped


def drop_summary(dropped) -> dict[str, int]:
    """Count dropped announcements by reason, for an honest 'what I hid' note."""
    counts: dict[str, int] = {}
    for _, verdict in dropped:
        counts[verdict.reason] = counts.get(verdict.reason, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: -kv[1]))
