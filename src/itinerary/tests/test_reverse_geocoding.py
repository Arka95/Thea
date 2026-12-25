"""Verify reverse-provider batching, response identity, persistent caches and bounded HTTP."""

import json
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

import pytest

from itinerary import places
from itinerary.places import GeoapifyReverseGeocoder, NominatimReverseGeocoder


@pytest.fixture
def clock(monkeypatch):
    """Provide deterministic provider timing without sleeping or changing the host clock."""
    now = [0.0]
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(places, "time", SimpleNamespace(monotonic=lambda: now[0], sleep=sleep))
    monkeypatch.setattr(places, "_NOMINATIM_LAST_REQUEST", float("-inf"))
    return sleeps


def test_geoapify_chunks_deduplicates_and_maps_original_queries(tmp_path, monkeypatch):
    """Split over 1,000 points and match reordered results using query GPS, not result GPS."""
    monkeypatch.setenv("THEA_GEOAPIFY_API_KEY", "fake-test-key")
    batches = []

    def respond(request, **kwargs):
        batch = json.loads(request.data)
        batches.append(batch)
        return [{"query": point, "city": "Leh", "lat": 99, "lon": 99} for point in reversed(batch)]

    transport = Mock(side_effect=respond)
    monkeypatch.setattr(places, "_geocoding_json", transport)
    points = [(index / 10000, 77.0) for index in range(1001)]
    cache = tmp_path / "cache.sqlite3"
    result = GeoapifyReverseGeocoder(cache_path=cache).lookup([*points, points[0]])
    assert [len(batch) for batch in batches] == [1000, 1]
    assert result == dict.fromkeys(points, "Leh")
    assert batches[0][0] == {"lat": 0.0, "lon": 77.0}
    assert GeoapifyReverseGeocoder(cache_path=cache).lookup(points) == result
    assert transport.call_count == 2


def test_geoapify_polls_owned_job_id_and_times_out(tmp_path, monkeypatch, clock):
    """Build polling requests on the trusted endpoint and stop pending jobs at the budget."""
    monkeypatch.setenv("THEA_GEOAPIFY_API_KEY", "fake-test-key")
    transport = Mock(
        side_effect=[
            {"status": "pending", "id": "job", "url": "https://unrelated.invalid/"},
            [{"query": {"lat": 34.0, "lon": 77.0}, "name": "Leh"}],
        ]
    )
    monkeypatch.setattr(places, "_geocoding_json", transport)
    assert GeoapifyReverseGeocoder(cache_path=tmp_path / "ok.db").lookup([(34, 77)]) == {
        (34, 77): "Leh"
    }
    request = transport.call_args.args[0]
    assert urlsplit(request.full_url).hostname == "api.geoapify.com"
    assert parse_qs(urlsplit(request.full_url).query)["id"] == ["job"]
    transport.side_effect = None
    transport.return_value = {"status": "pending", "id": "job"}
    with pytest.raises(TimeoutError, match="120 seconds"):
        GeoapifyReverseGeocoder(cache_path=tmp_path / "timeout.db").lookup([(34, 77)])


@pytest.mark.parametrize(
    "response",
    [
        [],
        [{"query": {"lat": 1, "lon": 1}, "name": "Wrong point"}],
        {"status": "failed"},
    ],
)
def test_geoapify_rejects_incomplete_or_unexpected_results(tmp_path, monkeypatch, response):
    """Fail instead of attaching unrelated or missing batch rows to a recording."""
    monkeypatch.setenv("THEA_GEOAPIFY_API_KEY", "fake-test-key")
    monkeypatch.setattr(places, "_geocoding_json", Mock(return_value=response))
    with pytest.raises((ValueError, TypeError)):
        GeoapifyReverseGeocoder(cache_path=tmp_path / "cache.db").lookup([(34, 77)])


def test_nominatim_is_sequential_rate_limited_and_cached(tmp_path, monkeypatch, clock):
    """Identify requests, persist results and avoid repeated requests across instances."""
    transport = Mock(return_value={"name": "", "address": {"village": "Village"}})
    monkeypatch.setattr(places, "_geocoding_json", transport)
    cache = tmp_path / "cache.sqlite3"
    geocoder = NominatimReverseGeocoder(user_agent="Thea test", cache_path=cache)
    points = [(34, 77), (35, 78)]
    assert geocoder.lookup([*points, points[0]]) == dict.fromkeys(points, "Village")
    assert clock == [15]
    assert transport.call_count == 2
    assert transport.call_args.args[0].get_header("User-agent") == "Thea test"
    other = NominatimReverseGeocoder(user_agent="Thea test", cache_path=cache)
    assert other.lookup(points) == dict.fromkeys(points, "Village")
    assert transport.call_count == 2


def test_nominatim_retains_successful_cache_entries_when_later_request_fails(
    tmp_path, monkeypatch, clock
):
    """Avoid repeating successful public lookups after an interrupted multi-point operation."""
    transport = Mock(
        side_effect=[{"address": {"village": "Leh"}}, RuntimeError("Connection unavailable")]
    )
    monkeypatch.setattr(places, "_geocoding_json", transport)
    geocoder = NominatimReverseGeocoder(user_agent="Thea test", cache_path=tmp_path / "cache.db")
    with pytest.raises(RuntimeError):
        geocoder.lookup([(34, 77), (35, 78)])
    transport.side_effect = None
    transport.return_value = {"address": {"village": "Other village"}}
    assert geocoder.lookup([(34, 77), (35, 78)]) == {
        (34, 77): "Leh",
        (35, 78): "Other village",
    }
    assert transport.call_count == 3


def test_credentials_required_and_transport_errors_do_not_expose_keys(
    tmp_path, monkeypatch, caplog
):
    """Require explicit Geoapify credentials and redact credential-bearing transport errors."""
    monkeypatch.delenv("THEA_GEOAPIFY_API_KEY", raising=False)
    with pytest.raises(ValueError, match="THEA_GEOAPIFY_API_KEY"):
        GeoapifyReverseGeocoder(cache_path=tmp_path / "cache.db")
    assert isinstance(places.default_reverse_geocoder(), NominatimReverseGeocoder)
    assert "THEA_GEOAPIFY_API_KEY is not set; using Nominatim" in caplog.text
    monkeypatch.setenv("THEA_GEOAPIFY_API_KEY", "fake-test-key")
    assert isinstance(places.default_reverse_geocoder(), GeoapifyReverseGeocoder)
    opener = Mock()
    opener.open.side_effect = HTTPError(
        "https://example.invalid/?apiKey=secret", 429, "secret", {}, None
    )
    monkeypatch.setattr(places, "build_opener", Mock(return_value=opener))
    with pytest.raises(RuntimeError, match="HTTP failure") as error:
        places._geocoding_json(Request("https://example.invalid/"))
    assert "secret" not in str(error.value)
