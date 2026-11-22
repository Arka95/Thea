"""Verify browser-search evidence, configuration and owned MCP session cleanup.

Fake async clients exercise transport-facing behavior without starting a browser
or contacting a search engine, including calls from an existing event loop.
"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import pytest

from itinerary.browser_search import PlaywrightMcpWebSearch


def result(payload=None, *, text="", is_error=False):
    """Build the MCP content forms consumed by browser evidence validation."""
    return SimpleNamespace(
        structured_content=payload,
        content=[SimpleNamespace(text=text)],
        is_error=is_error,
    )


@pytest.fixture
def browser(monkeypatch):
    """Provide an owned fake async connection with realistic browser tool replies."""
    pytest.importorskip("mcp")
    client = AsyncMock()
    client.__aenter__.return_value = client
    names = ("browser_navigate", "browser_evaluate", "browser_close")
    client.list_tools.return_value = SimpleNamespace(
        tools=[SimpleNamespace(name=name) for name in names]
    )
    payload = {
        "status": "ok",
        "results": [
            {"title": "Leh", "url": "https://example.test/leh", "snippet": "Altitude and map"}
        ],
    }
    client.call_tool.side_effect = [result(), result(payload), result()]
    search = PlaywrightMcpWebSearch()
    monkeypatch.setattr(search, "_client", lambda: client)
    return search, client, payload


def test_search_supports_active_event_loop_and_closes_session(browser):
    """Exercise synchronous search inside an async caller and verify owned cleanup."""
    search, client, payload = browser

    async def invoke():
        return search.search("Leh " * 100)

    assert asyncio.run(invoke()) == payload["results"]
    calls = client.call_tool.call_args_list
    query = parse_qs(urlsplit(calls[0].args[1]["url"]).query)["q"][0]
    assert len(query.split()) == 75
    assert [call.args[0] for call in calls] == [
        "browser_navigate",
        "browser_evaluate",
        "browser_close",
    ]
    client.__aexit__.assert_awaited_once()


def test_markdown_evaluation_and_redirects_are_normalized(browser):
    """Read Playwright's Result section and keep distinct attributable source URLs."""
    search, client, payload = browser
    payload["results"][0]["url"] = "//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.test%2Fleh"
    payload["results"] += [
        {"title": "Duplicate", "url": "https://example.test/leh", "snippet": "Repeated"},
        {"title": "Script", "url": "javascript:alert(1)", "snippet": ""},
        {"title": "Internal", "url": "/settings", "snippet": ""},
    ]
    client.call_tool.side_effect = [
        result(),
        result(text=f"### Result\n{json.dumps(payload)}\n### Ran Playwright code\n```js\n```"),
        result(),
    ]
    assert search.search("Leh") == [
        {"title": "Leh", "url": "https://example.test/leh", "snippet": "Altitude and map"}
    ]


@pytest.mark.parametrize(
    "failure", ["blocked", "unexpected_page", "tool", "grouped_tool", "timeout", "json"]
)
def test_search_errors_close_browser_and_transport(browser, failure):
    """Preserve actionable failures while releasing the search's browser and connection."""
    search, client, payload = browser
    if failure in {"blocked", "unexpected_page"}:
        payload["status"] = failure
        response = result(payload)
    elif failure == "tool":
        response = result(is_error=True)
    elif failure == "grouped_tool":
        response = ExceptionGroup(
            "transport", [ExceptionGroup("session", [ValueError("Browser search failed.")])]
        )
    elif failure == "timeout":
        response = TimeoutError()
    else:
        response = result(text="not JSON")
    client.call_tool.side_effect = [result(), response, result()]
    with pytest.raises((ValueError, TimeoutError)) as caught:
        search.search("Leh")
    if failure == "blocked":
        assert "human challenge" in str(caught.value)
    assert client.call_tool.call_args.args == ("browser_close", {})
    client.__aexit__.assert_awaited_once()


def test_missing_tools_fail_before_navigation(browser):
    """Reject an incompatible server before any browser operation is attempted."""
    search, client, _ = browser
    client.list_tools.return_value = SimpleNamespace(tools=[])
    with pytest.raises(ValueError, match="required browser tools"):
        search.search("Leh")
    client.call_tool.assert_not_awaited()
    client.__aexit__.assert_awaited_once()


def test_search_deadline_cancels_navigation_and_runs_cleanup(browser):
    """Cancel a stalled navigation at the operation deadline and close owned resources."""
    search, client, _ = browser
    search.timeout_sec = 0.01

    async def call(name, arguments):
        if name == "browser_navigate":
            await asyncio.Event().wait()
        return result()

    client.call_tool.side_effect = call
    with pytest.raises(TimeoutError):
        search.search("Leh")
    assert client.call_tool.call_args.args == ("browser_close", {})
    client.__aexit__.assert_awaited_once()


def test_cleanup_failure_logs_type_and_preserves_evidence(browser, caplog):
    """Keep collected evidence when browser cleanup reports a recoverable failure."""
    search, client, payload = browser
    client.call_tool.side_effect = [
        result(),
        result(payload),
        OSError("private transport detail"),
    ]
    assert search.search("Leh") == payload["results"]
    assert "browser cleanup failed (OSError)" in caplog.text
    assert "private transport detail" not in caplog.text
    client.__aexit__.assert_awaited_once()


def test_configuration_reuses_parent_playwright_entry(tmp_path, monkeypatch):
    """Discover the parent entry while preserving unrelated workspace configuration."""
    project = tmp_path / "Thea"
    (project / ".vscode").mkdir(parents=True)
    (project / ".vscode" / "mcp.json").write_text('{"servers":{}}', encoding="utf-8")
    parent_config = tmp_path / ".vscode" / "mcp.json"
    parent_config.parent.mkdir()
    content = json.dumps(
        {
            "servers": {
                "playwright": {
                    "type": "stdio",
                    "command": "npx",
                    "args": ["-y", "@playwright/mcp@latest"],
                    "env": {"BROWSER_SETTING": "${workspaceFolder}"},
                },
                "unrelated": {"command": "never-launched"},
            }
        }
    )
    parent_config.write_text(content, encoding="utf-8")
    monkeypatch.setattr("itinerary.browser_search.PROJECT_ROOT", project)
    configuration = PlaywrightMcpWebSearch()._configuration()
    assert configuration["command"] == "npx"
    assert configuration["args"] == [
        "-y",
        "@playwright/mcp@latest",
        "--isolated",
        "--headless",
    ]
    assert configuration["env"] == {"BROWSER_SETTING": str(tmp_path)}
    assert configuration["cwd"] == str(tmp_path)
    assert parent_config.read_text(encoding="utf-8") == content
    override = project / "browser.local.json"
    override.write_text(
        json.dumps({"mcpServers": {"playwright": {"command": "custom-browser"}}}),
        encoding="utf-8",
    )
    assert PlaywrightMcpWebSearch(str(override))._configuration()["command"] == "custom-browser"


@pytest.mark.parametrize(
    "entry",
    [
        {"type": "http", "url": "http://localhost:9000"},
        {"command": "npx", "args": ["--extension"]},
        {"command": "npx", "args": ["--cdp-endpoint=http://localhost:9222"]},
        {"command": "npx", "args": "invalid"},
    ],
)
def test_configuration_rejects_incompatible_browser_connections(tmp_path, entry):
    """Fail invalid launch shapes and attached-browser configurations before connecting."""
    path = tmp_path / "mcp.json"
    path.write_text(json.dumps({"servers": {"playwright": entry}}), encoding="utf-8")
    with pytest.raises(ValueError):
        PlaywrightMcpWebSearch(str(path))._configuration()


def test_evidence_bounds_results_and_rejects_malformed_rows():
    """Bound snippet volume and report invalid browser payloads as research failures."""
    rows = [
        {"title": "t" * 400, "url": f"https://example.test/{number}", "snippet": "s" * 2000}
        for number in range(8)
    ]
    evidence = PlaywrightMcpWebSearch._evidence({"status": "ok", "results": rows})
    assert len(evidence) == 5
    assert len(evidence[0]["title"]) == 300
    assert len(evidence[0]["snippet"]) == 1500
    assert PlaywrightMcpWebSearch._evidence({"status": "ok", "results": []}) == []
    with pytest.raises(ValueError, match="fields must be strings"):
        PlaywrightMcpWebSearch._evidence({"status": "ok", "results": [{"url": None}]})
