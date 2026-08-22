from datetime import datetime
from zoneinfo import ZoneInfo

from tracker.models import Announcement
from tracker.sheets import HEADER, format_row

IST = ZoneInfo("Asia/Kolkata")


def test_row_matches_the_header_and_carries_company_event_and_time(config):
    announcement = Announcement(
        exchange="BSE",
        source_id="abc",
        company="Acme Ltd",
        ticker="500001",
        headline="Board approved a dividend",
        category="Board Meeting",
        details="Full text",
        announced_at=datetime(2026, 8, 22, 14, 35, 12, tzinfo=IST),
        url="https://example.com/filing.pdf",
    )

    row = format_row(announcement, config, recorded_at=datetime(2026, 8, 22, 15, 0, 0, tzinfo=IST))

    assert len(row) == len(HEADER)
    assert dict(zip(HEADER, row))["Company Name"] == "Acme Ltd"
    assert dict(zip(HEADER, row))["What Happened"] == "Board approved a dividend"
    assert dict(zip(HEADER, row))["Announcement Time (IST)"] == "22-Aug-2026 14:35:12"
    assert dict(zip(HEADER, row))["Announcement Time (ISO)"] == "2026-08-22T14:35:12+05:30"
    assert row[0] == "BSE:abc"


def test_a_missing_timestamp_leaves_the_time_columns_blank(config):
    announcement = Announcement("NSE", "1", "Acme", "ACME", "Something", "", "", None, "")

    row = format_row(announcement, config)

    assert row[HEADER.index("Announcement Time (IST)")] == ""
    assert row[HEADER.index("Announcement Time (ISO)")] == ""
