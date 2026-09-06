"""Read the surviving filings and say, in plain English, what happened.

This is the only part of the pipeline that costs money, which is why the rules
in ``rules.py`` run first. Everything here is written so that a failure -- no
key, a rate limit, a malformed reply -- degrades to "unscored" rather than
taking the run down with it. An evening brief that is missing its scores is
still useful; a crashed tracker is not.

A note on what this deliberately does not do. It describes what a company told
the exchange and how much that matters. It does not tell anyone what to buy or
sell. The ``signal`` field describes the development's implication for the
business, not a view on the share price, and the wording of the prompt keeps it
that way.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Iterable, Sequence

from tracker.config import Config
from tracker.models import Announcement

log = logging.getLogger(__name__)

POSITIVE, NEGATIVE, NEUTRAL = "positive", "negative", "neutral"

SYSTEM_PROMPT = """You explain Indian stock exchange filings to people who invest \
but are not finance professionals.

For each filing you are given, produce:

1. plain_english - ONE sentence saying what actually happened, in everyday words. \
Name the company. Avoid jargon; where a term is unavoidable ("letter of intent", \
"insolvency"), explain it inside the sentence. Never begin with "The company \
announced that" - say the thing itself.

2. why_it_matters - One or two sentences on why a shareholder would care. If it \
genuinely does not matter much, say so plainly.

3. score - How material this is, 1 to 5:
   5 = changes the company's future (insolvency, a large acquisition, fraud, \
losing a major customer, results far from expectations)
   4 = clearly significant (a sizeable order win, senior management leaving, a \
court order, a credit rating change)
   3 = worth knowing (a moderate contract, unusual trading volume, a small \
acquisition, an operational update with numbers in it)
   2 = minor (routine business updates, small allotments)
   1 = procedural, of no consequence to an investor

4. signal - Whether this development is "positive", "negative" or "neutral" FOR \
THE COMPANY'S BUSINESS. This describes the event, not the share price, and is \
never a recommendation to buy or sell anything.

Be accurate above all. If the filing text is too thin to tell what happened, say \
that in plain_english and give it a low score rather than inventing detail. You \
are informing a reader, never advising them."""

_SCHEMA = {
    "type": "object",
    "properties": {
        "filings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "plain_english": {"type": "string"},
                    "why_it_matters": {"type": "string"},
                    "score": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
                    "signal": {"type": "string", "enum": [POSITIVE, NEGATIVE, NEUTRAL]},
                },
                "required": ["id", "plain_english", "why_it_matters", "score", "signal"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["filings"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Analysis:
    """What the reader made of one filing."""

    plain_english: str
    why_it_matters: str
    score: int
    signal: str

    @property
    def is_focus_worthy(self) -> bool:
        return self.score >= 3


def _describe(index: int, announcement: Announcement) -> str:
    parts = [
        f"[{index}]",
        f"Company: {announcement.company}",
        f"Ticker: {announcement.ticker or 'unknown'}",
        f"Exchange's event label: {announcement.headline}",
    ]
    if announcement.category:
        parts.append(f"Sector/category: {announcement.category}")
    if announcement.details:
        parts.append(f"Filing text: {announcement.details}")
    else:
        parts.append("Filing text: (none provided beyond the label)")
    return "\n".join(parts)


class Analyst:
    """Sends filings to Claude in batches and returns what it made of them."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self._client = None

    @property
    def available(self) -> bool:
        return bool(self.config.anthropic_api_key)

    def _get_client(self):
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic(api_key=self.config.anthropic_api_key)
        return self._client

    # -- public ------------------------------------------------------------
    def analyse(self, announcements: Sequence[Announcement]) -> dict[str, Analysis]:
        """Return an Analysis per announcement key, for as many as succeed.

        Missing keys simply mean that filing went unread; callers must cope
        with that rather than assume every announcement comes back scored.
        """
        if not announcements:
            return {}
        if not self.available:
            log.info("No ANTHROPIC_API_KEY set; skipping the reading layer")
            return {}

        capped = list(announcements)[: self.config.max_to_analyse]
        if len(announcements) > len(capped):
            log.warning(
                "Reading only %s of %s filings this run (TRACKER_MAX_TO_ANALYSE)",
                len(capped),
                len(announcements),
            )

        results: dict[str, Analysis] = {}
        for batch in _chunks(capped, self.config.analysis_batch_size):
            try:
                results.update(self._analyse_batch(batch))
            except Exception as exc:  # noqa: BLE001 - a bad batch must not end the run
                log.error("Could not read a batch of %s filings: %s", len(batch), exc)
        log.info("Read %s of %s filings", len(results), len(capped))
        return results

    # -- internals ---------------------------------------------------------
    def _analyse_batch(self, batch: Sequence[Announcement]) -> dict[str, Analysis]:
        prompt = "\n\n".join(_describe(i, a) for i, a in enumerate(batch))
        payload = self._request(
            f"Here are {len(batch)} filings from today. Explain each one.\n\n{prompt}"
        )

        by_index = {a_id: a for a_id, a in enumerate(batch)}
        out: dict[str, Analysis] = {}
        for row in payload.get("filings", []):
            announcement = by_index.get(row.get("id"))
            if announcement is None:
                continue
            out[announcement.key] = Analysis(
                plain_english=str(row.get("plain_english", "")).strip(),
                why_it_matters=str(row.get("why_it_matters", "")).strip(),
                score=int(row.get("score", 0)),
                signal=str(row.get("signal", NEUTRAL)).strip().lower(),
            )
        return out

    def _request(self, user_text: str) -> dict:
        client = self._get_client()
        kwargs = dict(
            model=self.config.model,
            max_tokens=8000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_text}],
            output_config={
                "effort": "low",
                "format": {"type": "json_schema", "schema": _SCHEMA},
            },
        )

        try:
            response = client.messages.create(**kwargs)
        except Exception as exc:  # noqa: BLE001 - narrowed by inspection below
            # `effort` is newer than `format`; on an SDK or model that rejects
            # the pair, drop it and keep the structured output, which matters more.
            if "effort" not in str(exc):
                raise
            log.warning("Model rejected the effort setting (%s); retrying without it", exc)
            kwargs["output_config"] = {"format": {"type": "json_schema", "schema": _SCHEMA}}
            response = client.messages.create(**kwargs)

        if getattr(response, "stop_reason", None) == "refusal":
            raise RuntimeError("The model declined to answer this batch")

        text = next((b.text for b in response.content if b.type == "text"), "")
        if not text:
            raise RuntimeError("The model returned no text block")
        return json.loads(text)


def _chunks(items: Sequence, size: int) -> Iterable[Sequence]:
    size = max(size, 1)
    for start in range(0, len(items), size):
        yield items[start : start + size]
