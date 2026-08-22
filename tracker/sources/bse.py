"""BSE corporate announcements.

BSE's API is public but checks the Referer/Origin headers, and pages results
25-at-a-time over a date window.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from tracker.models import Announcement, clean_text, truncate
from tracker.sources.base import Source, SourceError, first_value, get_json, new_session, parse_timestamp

log = logging.getLogger(__name__)

API_URL = "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
PAGE_REFERER = "https://www.bseindia.com/corporates/ann.html"
ATTACHMENT_BASE = "https://www.bseindia.com/xml-data/corpfiling/AttachLive/"
MAX_PAGES = 20

DATE_FORMATS = (
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%d-%m-%Y %H:%M:%S",
    "%d %b %Y %H:%M:%S",
)

ID_KEYS = ("NEWSID", "NewsId", "newsid")
COMPANY_KEYS = ("SLONGNAME", "SNAME", "Slongname", "COMPANYNAME")
SCRIP_KEYS = ("SCRIP_CD", "ScripCode", "scrip_cd")
HEADLINE_KEYS = ("HEADLINE", "NEWSSUB", "News_submission", "MORE")
DETAIL_KEYS = ("MORE", "NEWSSUB", "HEADLINE")
TIME_KEYS = ("DissemDT", "DT_TM", "News_submission_dt", "NEWS_DT")
CATEGORY_KEYS = ("CATEGORYNAME", "SUBCATNAME", "ANNOUNCEMENT_TYPE")
ATTACHMENT_KEYS = ("ATTACHMENTNAME", "AttachmentName")


class BSESource(Source):
    name = "bse"
    exchange = "BSE"

    def fetch(self) -> list[Announcement]:
        if self.fixture is not None:
            return self.parse(self._load_fixture())

        session = new_session({"Referer": PAGE_REFERER, "Origin": "https://www.bseindia.com"})
        today = date.today()
        start = today - timedelta(days=max(self.config.lookback_days, 0))

        announcements: list[Announcement] = []
        seen_ids: set[str] = set()
        for page in range(1, MAX_PAGES + 1):
            payload = get_json(
                session,
                API_URL,
                params={
                    "pageno": page,
                    "strCat": "-1",          # all categories
                    "strPrevDate": start.strftime("%Y%m%d"),
                    "strScrip": "",
                    "strSearch": "P",
                    "strToDate": today.strftime("%Y%m%d"),
                    "strType": "C",          # company announcements
                    "subcategory": "-1",
                },
                timeout=self.config.request_timeout,
            )
            page_items = self.parse(payload)
            if not page_items:
                break
            fresh = [a for a in page_items if a.key not in seen_ids]
            seen_ids.update(a.key for a in page_items)
            announcements.extend(fresh)
            if not fresh:
                # The API repeats the last page once it runs out of results.
                break
        else:
            log.warning("BSE paging stopped at the %s-page cap", MAX_PAGES)
        return announcements

    def parse(self, payload: Any) -> list[Announcement]:
        announcements = []
        for row in _rows(payload):
            if not isinstance(row, dict):
                continue
            announcement = self._to_announcement(row)
            if announcement is not None:
                announcements.append(announcement)
        return announcements

    def _to_announcement(self, row: dict[str, Any]) -> Announcement | None:
        company = clean_text(first_value(row, COMPANY_KEYS))
        headline = clean_text(first_value(row, HEADLINE_KEYS))
        details = clean_text(first_value(row, DETAIL_KEYS))
        if details == headline:
            details = ""
        if not company and not headline:
            return None

        attachment = clean_text(first_value(row, ATTACHMENT_KEYS))
        url = ""
        if attachment:
            url = attachment if attachment.startswith("http") else ATTACHMENT_BASE + attachment
        else:
            url = clean_text(first_value(row, ("NSURL",)))

        return Announcement(
            exchange=self.exchange,
            source_id=clean_text(first_value(row, ID_KEYS)),
            company=company,
            ticker=clean_text(first_value(row, SCRIP_KEYS)),
            headline=headline or "(no subject given)",
            category=clean_text(first_value(row, CATEGORY_KEYS)),
            details=truncate(details, self.config.max_detail_chars),
            announced_at=parse_timestamp(first_value(row, TIME_KEYS), DATE_FORMATS, self.config.tz),
            url=url,
        )


def _rows(payload: Any) -> list[Any]:
    if isinstance(payload, dict):
        for key in ("Table", "table", "data", "d"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
        return []
    if isinstance(payload, list):
        return payload
    raise SourceError(f"Unexpected BSE payload type: {type(payload).__name__}")
