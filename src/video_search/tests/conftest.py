"""Isolate search units in a temporary data directory with the mock catalogue and a fake model."""

from types import SimpleNamespace

import pytest

from video_search.tests.fake_encoder import FakeEncoder
from video_search.tests.mock_library import save_rows


@pytest.fixture(autouse=True)
def catalogue_path(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr("utils.settings.resolve_data_dir", lambda source: str(data))
    monkeypatch.setattr(
        "video_metadata.catalogue.default_gazetteer", lambda: SimpleNamespace(lookup=lambda name: None)
    )
    return data / "video-index.sqlite3"


@pytest.fixture(autouse=True)
def encoder(monkeypatch):
    """Replace the downloaded model with a deterministic fake."""
    fake = FakeEncoder()
    monkeypatch.setattr("video_search.search.load_encoder", lambda name: fake)
    return fake


@pytest.fixture
def library(catalogue_path):
    """Save the itinerary-based mock catalogue and return its ``Video`` records."""
    return save_rows(catalogue_path)
