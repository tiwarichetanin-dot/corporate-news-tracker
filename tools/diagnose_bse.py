r"""Work out why BSE returns an empty document.

Every variant prints the RAW response body, so nothing is hidden by parsing.

Run:  python tools\diagnose_bse.py      (Windows)
"""

from __future__ import annotations

import datetime
import sys

sys.path.insert(0, ".")

from tracker.sources.base import new_session  # noqa: E402

ANN_PAGE = "https://www.bseindia.com/corporates/ann.html"
API = "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
ALT_ENDPOINTS = [
    "https://api.bseindia.com/BseIndiaAPI/api/AnnGetData/w",
    "https://api.bseindia.com/BseIndiaAPI/api/getAnnouncement/w",
    "https://api.bseindia.com/BseIndiaAPI/api/AnnouncementData/w",
]

BROWSERISH = {
    "sec-ch-ua": '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-site",
}

LINE = "=" * 70
today = datetime.date.today()


def base_params(lookback: int = 7) -> dict:
    start = today - datetime.timedelta(days=lookback)
    return {
        "pageno": 1,
        "strCat": "-1",
        "strPrevDate": start.strftime("%Y%m%d"),
        "strScrip": "",
        "strSearch": "P",
        "strToDate": today.strftime("%Y%m%d"),
        "strType": "C",
        "subcategory": "-1",
    }


def show(label: str, response) -> None:
    body = response.text
    print(f"    status {response.status_code} | {len(response.content)} bytes | "
          f"type {response.headers.get('Content-Type', '-')}")
    print(f"    RAW BODY: {body[:400]!r}")


def attempt(label: str, session, url: str, params: dict | None) -> None:
    print(f"\n--- {label}")
    try:
        response = session.get(url, params=params, timeout=30)
    except Exception as exc:  # noqa: BLE001 - the failure mode is the data here
        print(f"    FAILED: {type(exc).__name__}: {exc}")
        return
    show(label, response)


def main() -> None:
    print(LINE)
    print("BSE deep probe -", today)
    print(LINE)

    # 1. Is the ordinary website reachable at all from this machine?
    plain = new_session()
    print("\n=== 1. the public announcements page (not the API)")
    attempt("GET bseindia.com/corporates/ann.html", plain, ANN_PAGE, None)
    print(f"    cookies picked up: {sorted(c.name for c in plain.cookies)}")

    # 2. The API using the cookies that page just handed out.
    print("\n=== 2. API reusing those cookies")
    plain.headers.update({"Referer": ANN_PAGE, "Origin": "https://www.bseindia.com"})
    attempt("API with page cookies", plain, API, base_params())

    # 3. A fresh session, no cookies (what the tracker does today).
    print("\n=== 3. API with a fresh session, no cookies")
    fresh = new_session({"Referer": ANN_PAGE, "Origin": "https://www.bseindia.com"})
    attempt("API bare", fresh, API, base_params())

    # 4. Same, plus the sec-* headers a real Chrome sends.
    print("\n=== 4. API with full browser headers")
    browserish = new_session({"Referer": ANN_PAGE, "Origin": "https://www.bseindia.com", **BROWSERISH})
    attempt("API browser-like", browserish, API, base_params())

    # 5. No query parameters at all -- does the endpoint itself respond?
    print("\n=== 5. API with no parameters")
    attempt("API no params", browserish, API, None)

    # 6. Other endpoint spellings.
    print("\n=== 6. alternative endpoint paths")
    for url in ALT_ENDPOINTS:
        attempt(url.rsplit("/", 2)[-2], browserish, url, base_params())

    print("\n" + LINE)
    print("Done. Send everything above.")


if __name__ == "__main__":
    main()
