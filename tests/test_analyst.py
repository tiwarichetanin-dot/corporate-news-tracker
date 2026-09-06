"""The analyst is exercised against a stand-in client -- no API key, no spend."""

import json

import pytest

from tracker.analyst import Analyst
from tracker.models import Announcement


class FakeBlock:
    type = "text"

    def __init__(self, text):
        self.text = text


class FakeResponse:
    stop_reason = "end_turn"

    def __init__(self, payload):
        self.content = [FakeBlock(json.dumps(payload))]


class FakeMessages:
    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responder(kwargs)


class FakeClient:
    def __init__(self, responder):
        self.messages = FakeMessages(responder)


def _ann(source_id, company="Acme Ltd", headline="Press Release", details="We won something."):
    return Announcement("NSE", source_id, company, "ACME", headline, "", details, None, "")


def _reply(rows):
    return lambda kwargs: FakeResponse({"filings": rows})


def _wire(config, responder):
    config.anthropic_api_key = "test-key"
    analyst = Analyst(config)
    client = FakeClient(responder)
    analyst._client = client
    return analyst, client


# -- the happy path --------------------------------------------------------

def test_each_filing_comes_back_with_a_sentence_and_a_score(config):
    analyst, _ = _wire(config, _reply([
        {"id": 0, "plain_english": "Acme won a contract.", "why_it_matters": "More revenue.",
         "score": 4, "signal": "positive"},
    ]))

    out = analyst.analyse([_ann("1")])

    result = out["NSE:1"]
    assert result.plain_english == "Acme won a contract."
    assert result.score == 4
    assert result.signal == "positive"
    assert result.is_focus_worthy


def test_results_are_matched_back_by_id_not_by_order(config):
    """A reply that comes back reordered must still land on the right filing."""
    analyst, _ = _wire(config, _reply([
        {"id": 1, "plain_english": "Second one.", "why_it_matters": "x", "score": 5,
         "signal": "negative"},
        {"id": 0, "plain_english": "First one.", "why_it_matters": "y", "score": 2,
         "signal": "neutral"},
    ]))

    out = analyst.analyse([_ann("a"), _ann("b")])

    assert out["NSE:a"].plain_english == "First one."
    assert out["NSE:b"].plain_english == "Second one."


def test_filings_are_sent_in_batches(config):
    config.analysis_batch_size = 2
    analyst, client = _wire(config, _reply([]))

    analyst.analyse([_ann(str(i)) for i in range(5)])

    assert len(client.messages.calls) == 3          # 2 + 2 + 1


def test_the_request_asks_for_structured_output_from_the_configured_model(config):
    analyst, client = _wire(config, _reply([]))

    analyst.analyse([_ann("1")])

    sent = client.messages.calls[0]
    assert sent["model"] == config.model
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert "score" in json.dumps(sent["output_config"]["format"]["schema"])


def test_the_prompt_carries_the_company_and_the_filing_text(config):
    analyst, client = _wire(config, _reply([]))

    analyst.analyse([_ann("1", company="Tata Motors", details="Bought a plant.")])

    prompt = client.messages.calls[0]["messages"][0]["content"]
    assert "Tata Motors" in prompt
    assert "Bought a plant." in prompt


# -- spend controls --------------------------------------------------------

def test_nothing_is_sent_without_a_key(config):
    config.anthropic_api_key = ""
    analyst = Analyst(config)

    assert analyst.available is False
    assert analyst.analyse([_ann("1")]) == {}


def test_the_run_is_capped_so_a_busy_day_cannot_run_up_a_bill(config):
    config.max_to_analyse = 3
    config.analysis_batch_size = 10
    analyst, client = _wire(config, _reply([]))

    analyst.analyse([_ann(str(i)) for i in range(50)])

    prompt = client.messages.calls[0]["messages"][0]["content"]
    assert len(client.messages.calls) == 1
    assert prompt.count("Company:") == 3


def test_an_empty_list_makes_no_call_at_all(config):
    analyst, client = _wire(config, _reply([]))

    assert analyst.analyse([]) == {}
    assert client.messages.calls == []


# -- failure must degrade, never crash -------------------------------------

def test_one_failing_batch_does_not_lose_the_others(config):
    config.analysis_batch_size = 1
    state = {"n": 0}

    def flaky(kwargs):
        state["n"] += 1
        if state["n"] == 1:
            raise RuntimeError("rate limited")
        return FakeResponse({"filings": [
            {"id": 0, "plain_english": "Fine.", "why_it_matters": "x", "score": 3,
             "signal": "neutral"}
        ]})

    analyst, _ = _wire(config, flaky)

    out = analyst.analyse([_ann("a"), _ann("b")])

    assert "NSE:a" not in out
    assert out["NSE:b"].plain_english == "Fine."


def test_unparseable_output_is_survivable(config):
    def broken(kwargs):
        class R:
            stop_reason = "end_turn"
            content = [FakeBlock("this is not json")]
        return R()

    analyst, _ = _wire(config, broken)

    assert analyst.analyse([_ann("1")]) == {}


def test_a_refusal_is_treated_as_a_failed_batch(config):
    def refused(kwargs):
        class R:
            stop_reason = "refusal"
            content = [FakeBlock("{}")]
        return R()

    analyst, _ = _wire(config, refused)

    assert analyst.analyse([_ann("1")]) == {}


def test_an_effort_rejection_is_retried_without_it(config):
    """`effort` is newer than `format`; losing it must not lose the whole batch."""
    seen = []

    def picky(kwargs):
        seen.append(kwargs["output_config"])
        if "effort" in kwargs["output_config"]:
            raise TypeError("unexpected keyword argument 'effort'")
        return FakeResponse({"filings": [
            {"id": 0, "plain_english": "Worked.", "why_it_matters": "x", "score": 3,
             "signal": "neutral"}
        ]})

    analyst, _ = _wire(config, picky)

    out = analyst.analyse([_ann("1")])

    assert len(seen) == 2
    assert "effort" not in seen[1]
    assert out["NSE:1"].plain_english == "Worked."


def test_an_unrelated_error_is_not_silently_retried(config):
    def broken(kwargs):
        raise ValueError("something else entirely")

    analyst, client = _wire(config, broken)

    assert analyst.analyse([_ann("1")]) == {}
    assert len(client.messages.calls) == 1      # no pointless second attempt
