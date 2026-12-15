"""Every test that touches storage gets its own empty data directory."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ["MARKETLENS_OFFLINE"] = "1"      # the polite client refuses every request: tests never touch the network

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    from marketlens.db import duck, sqlite

    monkeypatch.setenv("MARKETLENS_DATA_DIR", str(tmp_path))
    duck.close()
    duck._local.__dict__.clear()
    sqlite.reset_for_tests()
    duck.connect()
    yield tmp_path
    duck.close()
    duck._local.__dict__.clear()
    sqlite.reset_for_tests()


@pytest.fixture()
def fixtures() -> Path:
    return FIXTURES
