r"""Find the parameter set BSE's announcement API actually accepts.

AnnGetData answers "No Record Found!" rather than an empty document, so it
parses our query and rejects it on filters. This varies one filter at a time
to find which one is wrong.

Run:  python tools\diagnose_bse2.py     (Windows)
"""

from __future__ import annotations

import datetime
import sys

sys.path.insert(0, ".")

from tracker.sources.base import new_session  # noqa: E402

ENDPOINTS = {
    "AnnGetData": "https://api.bseindia.com/BseIndiaAPI/api/AnnGetData/w",
    "AnnSubCategoryGetData": "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w",
}
REFERER = "https://www.bseindia.com/corporates/ann.html"

today = datetime.date.today()
week = today - datetime.timedelta(days=7)
month = today - datetime.timedelta(days=30)

YMD = "%Y%m%d"


def params(**overrides) -> dict:
    base = {
        "pageno": 1,
        "strCat": "-1",
        "strPrevDate": week.strftime(YMD),
        "strScrip": "",
        "strSearch": "P",
        "strToDate": today.strftime(YMD),
        "strType": "C",
    }
    base.update(overrides)
    return {k: v for k, v in base.items() if v is not None}


# One dimension changed per row, so whichever row returns data names the culprit.
VARIANTS = [
    ("baseline (7 days)",              params()),
    ("strType=A",                      params(strType="A")),
    ("strType empty",                  params(strType="")),
    ("strSearch empty",                params(strSearch="")),
    ("strSearch=A",                    params(strSearch="A")),
    ("strCat empty",                   params(strCat="")),
    ("no dates at all",                params(strPrevDate=None, strToDate=None)),
    ("30-day window",                  params(strPrevDate=month.strftime(YMD))),
    ("dates as DD/MM/YYYY",            params(strPrevDate=week.strftime("%d/%m/%Y"),
                                              strToDate=today.strftime("%d/%m/%Y"))),
    ("dates as YYYY-MM-DD",            params(strPrevDate=week.strftime("%Y-%m-%d"),
                                              strToDate=today.strftime("%Y-%m-%d"))),
    ("specific scrip: Reliance",       params(strScrip="500325")),
    ("scrip Reliance, no dates",       params(strScrip="500325", strPrevDate=None, strToDate=None)),
    ("with subcategory=-1",            params(subcategory="-1")),
    ("minimal: pageno only",           {"pageno": 1}),
]

LINE = "=" * 70


def looks_like_data(body: str) -> bool:
    return len(body) > 120 and "No Record" not in body


def main() -> None:
    session = new_session({"Referer": REFERER, "Origin": "https://www.bseindia.com"})
    print(LINE)
    print(f"BSE parameter sweep - {today}")
    print(LINE)

    hits = []
    for label, query in VARIANTS:
        print(f"\n--- {label}")
        for name, url in ENDPOINTS.items():
            try:
                r = session.get(url, params=query, timeout=30)
            except Exception as exc:  # noqa: BLE001
                print(f"    {name:24} FAILED {type(exc).__name__}")
                continue
            body = r.text
            flag = "  <<< DATA" if looks_like_data(body) else ""
            print(f"    {name:24} {r.status_code} {len(r.content):>6}B  {body[:110]!r}{flag}")
            if looks_like_data(body):
                hits.append((label, name, url, query, body))

    print("\n" + LINE)
    if hits:
        label, name, url, query, body = hits[0]
        print(f"FIRST WORKING COMBINATION: {label}  via {name}")
        print(f"url    : {url}")
        print(f"params : {query}")
        print(f"\nfull first 1500 chars:\n{body[:1500]}")
    else:
        print("No combination returned data.")
    print(LINE)


if __name__ == "__main__":
    main()
