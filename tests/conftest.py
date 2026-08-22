import json
from pathlib import Path

import pytest

from tracker.config import Config

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def config(tmp_path) -> Config:
    cfg = Config()
    cfg.state_file = str(tmp_path / "seen.json")
    return cfg


@pytest.fixture
def nse_payload():
    return json.loads((FIXTURES / "nse_sample.json").read_text())


@pytest.fixture
def bse_payload():
    return json.loads((FIXTURES / "bse_sample.json").read_text())
