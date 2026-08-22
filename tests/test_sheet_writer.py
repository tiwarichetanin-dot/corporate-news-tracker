"""Exercise SheetWriter against a stand-in gspread client.

Verifies the calls we make into gspread, without a network or credentials.
"""

import sys
import types

import pytest

from tracker.config import ConfigError
from tracker.models import Announcement
from tracker.sheets import HEADER, SheetWriter


class FakeWorksheet:
    def __init__(self, rows=None, title="Announcements"):
        self.title = title
        self._rows = rows or []
        self.appended = []
        self.frozen = None
        self.formatted = []
        self.updates = []

    def row_values(self, row):
        return list(self._rows[row - 1]) if len(self._rows) >= row else []

    def col_values(self, col):
        return [r[col - 1] if len(r) >= col else "" for r in self._rows]

    def update(self, values, range_name=None, **kwargs):
        self.updates.append((range_name, values))
        self._rows = list(values) + self._rows[len(values):]

    def append_rows(self, values, **kwargs):
        self.appended.append((values, kwargs))
        self._rows.extend(values)

    def freeze(self, rows=None, cols=None):
        self.frozen = (rows, cols)

    def format(self, ranges, fmt):
        self.formatted.append((ranges, fmt))


class FakeSpreadsheet:
    def __init__(self, worksheets=None):
        self.worksheets = worksheets if worksheets is not None else {}
        self.added = []

    def worksheet(self, title):
        if title not in self.worksheets:
            raise KeyError(f"WorksheetNotFound: {title}")
        return self.worksheets[title]

    def add_worksheet(self, title, rows, cols):
        sheet = FakeWorksheet(title=title)
        self.worksheets[title] = sheet
        self.added.append((title, rows, cols))
        return sheet


@pytest.fixture
def fake_gspread(monkeypatch):
    """Install a stub `gspread` module and return the spreadsheet it hands out."""
    spreadsheet = FakeSpreadsheet()
    module = types.ModuleType("gspread")

    class FakeClient:
        def open_by_key(self, key):
            if key == "missing":
                raise RuntimeError("404: requested entity was not found")
            return spreadsheet

        def open_by_url(self, url):
            return spreadsheet

    module.authorize = lambda creds: FakeClient()
    monkeypatch.setitem(sys.modules, "gspread", module)
    monkeypatch.setattr(SheetWriter, "_credentials", lambda self: object())
    return spreadsheet


@pytest.fixture
def writer_config(config):
    config.spreadsheet_id = "sheet-123"
    config.service_account_file = "unused.json"
    return config


def test_a_missing_worksheet_is_created_with_a_bold_frozen_header(writer_config, fake_gspread):
    worksheet = SheetWriter(writer_config).worksheet()

    assert fake_gspread.added == [("Announcements", 1000, len(HEADER))]
    assert worksheet.updates == [("A1", [HEADER])]
    assert worksheet.frozen == (1, None)
    assert worksheet.formatted[0][0] == "A1:K1"


def test_an_existing_header_is_left_alone(writer_config, fake_gspread):
    existing = FakeWorksheet(rows=[list(HEADER)])
    fake_gspread.worksheets["Announcements"] = existing

    SheetWriter(writer_config).worksheet()

    assert existing.updates == []
    assert fake_gspread.added == []


def test_the_worksheet_is_opened_once_and_reused(writer_config, fake_gspread):
    writer = SheetWriter(writer_config)

    assert writer.worksheet() is writer.worksheet()
    assert len(fake_gspread.added) == 1


def test_existing_keys_reads_column_a_without_the_header(writer_config, fake_gspread):
    fake_gspread.worksheets["Announcements"] = FakeWorksheet(
        rows=[list(HEADER), ["NSE:1", "NSE"], ["BSE:2", "BSE"], ["", ""]]
    )

    assert SheetWriter(writer_config).existing_keys() == {"NSE:1", "BSE:2"}


def test_append_writes_one_row_per_announcement_in_header_order(writer_config, fake_gspread):
    writer = SheetWriter(writer_config)
    announcements = [
        Announcement("NSE", "1", "Acme Ltd", "ACME", "Board meeting", "", "", None, ""),
        Announcement("BSE", "2", "Beta Ltd", "500001", "Dividend declared", "", "", None, ""),
    ]

    written = writer.append(announcements)

    rows, kwargs = writer.worksheet().appended[0]
    assert written == 2
    assert len(rows) == 2
    assert all(len(row) == len(HEADER) for row in rows)
    assert rows[0][HEADER.index("Company Name")] == "Acme Ltd"
    assert rows[1][HEADER.index("What Happened")] == "Dividend declared"
    assert kwargs["value_input_option"] == "USER_ENTERED"
    assert kwargs["insert_data_option"] == "INSERT_ROWS"


def test_appending_nothing_does_not_call_the_api(writer_config, fake_gspread):
    writer = SheetWriter(writer_config)

    assert writer.append([]) == 0
    assert writer._worksheet is None


def test_an_unopenable_spreadsheet_explains_the_sharing_step(writer_config, fake_gspread):
    writer_config.spreadsheet_id = "missing"

    with pytest.raises(ConfigError, match="shared with the service account"):
        SheetWriter(writer_config).worksheet()
