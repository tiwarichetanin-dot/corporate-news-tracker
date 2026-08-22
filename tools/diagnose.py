r"""Print exactly what NSE and BSE send back, so parsing can be fixed against reality.

Run:  python tools\diagnose.py       (Windows)
      python tools/diagnose.py       (Mac/Linux)

Prints status codes, headers and a short preview of each response body. It
sends no credentials and never touches your Google Sheet.
"""

from __future__ import annotations

import datetime
import json
import sys

sys.path.insert(0, ".")

from tracker.sources.base import new_session  # noqa: E402

NSE_HOME = "https://www.nseindia.com/"
NSE_PAGE = "https://www.nseindia.com/companies-listing/corporate-filings-announcements"
NSE_API = "https://www.nseindia.com/api/corporate-announcements"
BSE_API = "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
BSE_REFERER = "https://www.bseindia.com/corporates/ann.html"

LINE = "=" * 70


def describe(response) -> None:
    print(f"  status          : {response.status_code}")
    print(f"  content-type    : {response.headers.get('Content-Type', '-')}")
    print(f"  content-encoding: {response.headers.get('Content-Encoding', '-')}")
    print(f"  length          : {len(response.content)} bytes")
    preview = response.text[:300].replace("\n", " ").replace("\r", " ")
    print(f"  body starts with: {preview!r}")


def try_json(response):
    try:
        return response.json()
    except Exception as exc:  # noqa: BLE001 - this is the thing being diagnosed
        print(f"  JSON parse      : FAILED ({exc})")
        return None


def check_nse() -> None:
    print(LINE)
    print("NSE")
    print(LINE)
    session = new_session({"Referer": NSE_PAGE})
    for url in (NSE_HOME, NSE_PAGE):
        try:
            r = session.get(url, timeout=30)
            print(f"bootstrap {url}\n  status {r.status_code}, cookies now: {len(session.cookies)}")
        except Exception as exc:  # noqa: BLE001
            print(f"bootstrap {url}\n  FAILED: {type(exc).__name__}: {exc}")

    print(f"cookie names: {sorted(c.name for c in session.cookies)}")
    print(f"\nAPI {NSE_API}?index=equities")
    try:
        r = session.get(NSE_API, params={"index": "equities"}, timeout=30)
    except Exception as exc:  # noqa: BLE001
        print(f"  FAILED: {type(exc).__name__}: {exc}")
        return
    describe(r)
    payload = try_json(r)
    if payload is None:
        return
    rows = payload if isinstance(payload, list) else payload.get("data", payload)
    print(f"  parsed type     : {type(payload).__name__}")
    if isinstance(payload, dict):
        print(f"  top-level keys  : {list(payload)[:12]}")
    if isinstance(rows, list):
        print(f"  row count       : {len(rows)}")
        if rows:
            print(f"  first row keys  : {list(rows[0])}")
            print(f"  first row       : {json.dumps(rows[0], indent=2)[:900]}")


def check_bse() -> None:
    print()
    print(LINE)
    print("BSE")
    print(LINE)
    session = new_session({"Referer": BSE_REFERER, "Origin": "https://www.bseindia.com"})
    today = datetime.date.today()

    # Several parameter spellings are tried; whichever returns rows is the right one.
    variants = [
        ("current code (2-day window, subcategory=-1)", 2, {"strSearch": "P", "subcategory": "-1"}),
        ("subcategory empty", 2, {"strSearch": "P", "subcategory": ""}),
        ("strSearch empty", 2, {"strSearch": "", "subcategory": "-1"}),
        ("both empty", 2, {"strSearch": "", "subcategory": ""}),
        ("7-day window", 7, {"strSearch": "P", "subcategory": "-1"}),
    ]

    for label, lookback, extra in variants:
        start = today - datetime.timedelta(days=lookback)
        params = {
            "pageno": 1,
            "strCat": "-1",
            "strPrevDate": start.strftime("%Y%m%d"),
            "strScrip": "",
            "strToDate": today.strftime("%Y%m%d"),
            "strType": "C",
            **extra,
        }
        print(f"\n--- {label}")
        print(f"    dates {params['strPrevDate']} -> {params['strToDate']}")
        try:
            r = session.get(BSE_API, params=params, timeout=30)
        except Exception as exc:  # noqa: BLE001
            print(f"    FAILED: {type(exc).__name__}: {exc}")
            continue
        print(f"    status {r.status_code}, {len(r.content)} bytes")
        try:
            payload = r.json()
        except Exception as exc:  # noqa: BLE001
            print(f"    JSON parse FAILED ({exc})")
            print(f"    body starts: {r.text[:200]!r}")
            continue
        if isinstance(payload, dict):
            counts = {k: (len(v) if isinstance(v, list) else v) for k, v in payload.items()}
            print(f"    keys/counts: {counts}")
            table = payload.get("Table")
            if isinstance(table, list) and table:
                print(f"    first row keys: {list(table[0])}")
                print(f"    sample: {json.dumps(table[0], indent=2)[:900]}")
                return  # a working variant was found; no need to try the rest
        else:
            print(f"    unexpected payload type: {type(payload).__name__}")


if __name__ == "__main__":
    check_nse()
    check_bse()
    print("\n" + LINE)
    print("Done. Copy everything above and send it back.")
