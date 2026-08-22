from tracker.sources.bse import BSESource
from tracker.sources.nse import NSESource


def test_nse_parses_company_event_and_time(config, nse_payload):
    items = NSESource(config).parse(nse_payload)

    assert len(items) == 3
    first = items[0]
    assert first.exchange == "NSE"
    assert first.company == "Reliance Industries Limited"
    assert first.ticker == "RELIANCE"
    assert first.headline == "Board Meeting Intimation"
    assert first.announced_at.strftime("%Y-%m-%d %H:%M:%S") == "2026-08-22 14:35:12"
    assert first.announced_at.tzinfo is not None
    assert first.url.endswith(".pdf")
    assert first.key == "NSE:1180921"


def test_nse_strips_html_from_details(config, nse_payload):
    infy = NSESource(config).parse(nse_payload)[1]
    assert "<p>" not in infy.details
    assert infy.details.startswith("Resignation of Mr. A. Kumar")


def test_nse_drops_details_that_only_repeat_the_headline(config, nse_payload):
    tata = NSESource(config).parse(nse_payload)[2]
    assert tata.headline == "Acquisition"
    assert tata.details == ""


def test_bse_parses_company_event_and_time(config, bse_payload):
    items = BSESource(config).parse(bse_payload)

    assert len(items) == 2
    first = items[0]
    assert first.exchange == "BSE"
    assert first.company == "Reliance Industries Ltd"
    assert first.ticker == "500325"
    assert "RELIANCE INDUSTRIES LTD." in first.headline
    assert "<B>" not in first.headline
    assert first.announced_at.strftime("%Y-%m-%d %H:%M:%S") == "2026-08-22 14:36:20"
    assert first.url.startswith("https://www.bseindia.com/xml-data/corpfiling/AttachLive/")
    assert first.key == "BSE:3f2b1a90-77c1-4b0e-9a11-6c2f8de41111"


def test_sources_tolerate_empty_and_odd_payloads(config):
    assert NSESource(config).parse([]) == []
    assert NSESource(config).parse({"data": []}) == []
    assert BSESource(config).parse({"Table": []}) == []
    assert BSESource(config).parse({}) == []
    assert NSESource(config).parse([None, "junk"]) == []


def test_missing_id_falls_back_to_a_stable_fingerprint(config):
    row = {"sm_name": "Acme Ltd", "symbol": "ACME", "desc": "Fire at plant",
           "exchdisstime": "22-Aug-2026 10:00:00"}
    first = NSESource(config).parse([row])[0]
    second = NSESource(config).parse([dict(row)])[0]
    assert first.key == second.key
    assert first.key.startswith("NSE:h")


def test_details_are_truncated_to_the_configured_limit(config, bse_payload):
    config.max_detail_chars = 40
    item = BSESource(config).parse(bse_payload)[0]
    assert len(item.details) <= 40
    assert item.details.endswith("…")


def test_nse_falls_back_to_the_undated_call_when_the_range_returns_nothing(config, nse_payload, monkeypatch):
    """NSE ignores the date range on some responses; the undated call must still run."""
    source = NSESource(config)
    calls = []

    def fake_get(session, params):
        calls.append(params)
        return [] if "from_date" in params else nse_payload

    monkeypatch.setattr(source, "_bootstrap", lambda *a, **k: None)
    monkeypatch.setattr(source, "_get", fake_get)
    monkeypatch.setattr("tracker.sources.nse.new_session", lambda *a, **k: object())

    items = source.fetch()

    assert len(calls) == 2
    assert "from_date" in calls[0] and "to_date" in calls[0]
    assert "from_date" not in calls[1]
    assert len(items) == 3


def test_nse_keeps_the_dated_results_when_they_are_present(config, nse_payload, monkeypatch):
    source = NSESource(config)
    calls = []

    def fake_get(session, params):
        calls.append(params)
        return nse_payload

    monkeypatch.setattr(source, "_bootstrap", lambda *a, **k: None)
    monkeypatch.setattr(source, "_get", fake_get)
    monkeypatch.setattr("tracker.sources.nse.new_session", lambda *a, **k: object())

    items = source.fetch()

    assert len(calls) == 1          # no second, undated call
    assert len(items) == 3
