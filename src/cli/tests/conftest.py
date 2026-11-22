"""Prevent native command units from touching the user's catalogue or datasets."""

from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def catalogue_path(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr("utils.settings.resolve_data_dir", lambda source: str(data))
    monkeypatch.setattr("cli.commands.resolve_data_dir", lambda source: str(data))
    monkeypatch.setattr("itinerary.operations.resolve_data_dir", lambda source: str(data))
    monkeypatch.setattr("tools.walkdir.run_ffprobe", lambda path: None)
    monkeypatch.setattr(
        "tools.walkdir.default_geocoder",
        lambda: SimpleNamespace(country=lambda latitude, longitude: None),
    )
    monkeypatch.setattr(
        "tools.catalogue.default_gazetteer", lambda: SimpleNamespace(lookup=lambda name: None)
    )
    return data / "video-index.sqlite3"
