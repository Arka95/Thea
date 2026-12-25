"""Collect public search evidence through the configured Playwright MCP server.

The adapter reads the workspace's browser launch configuration, opens an
isolated browser session and projects search-result text into cited snippets.
The MCP connection and browser belong to a single bounded search operation.
"""

from __future__ import annotations

import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from utils.paths import PROJECT_ROOT

logger = logging.getLogger("thea")

_RESULT_SCRIPT = """() => {
    const challenge = document.body?.innerText.includes(
        'Please complete the following challenge to confirm this search was made by a human');
    if (challenge || document.querySelector('#anomaly-form, .anomaly-modal, [id*="captcha"]'))
        return {status: 'blocked', results: []};
    const results = [...document.querySelectorAll('.result')].map(row => {
        const link = row.querySelector('.result__a');
        return {
            title: link?.textContent?.trim() || '',
            url: link?.href || '',
            snippet: row.querySelector('.result__snippet')?.textContent?.trim() || ''
        };
    }).filter(row => row.url).slice(0, 5);
    const empty = document.querySelector('.no-results, .no-results__message');
    return {status: results.length || empty ? 'ok' : 'unexpected_page', results};
}"""


class PlaywrightMcpWebSearch:
    """Adapt browser-rendered DuckDuckGo results to itinerary evidence.

    An existing stdio MCP definition supplies the command and environment.
    A worker thread bridges synchronous CLI handlers and async MCP transport,
    including callers already running an event loop.
    """

    def __init__(self, config_path: str | None = None, timeout_sec: int = 30):
        """Store an optional MCP config override and a positive search timeout."""
        if timeout_sec <= 0:
            raise ValueError("Search timeout must be positive.")
        self.config_path = config_path
        self.timeout_sec = timeout_sec

    def _configuration(self) -> dict:
        """Select the Playwright entry from project, then parent workspace config.

        Workspace-relative launch paths resolve against the selected config's
        workspace, preserving the existing command and environment values.
        """
        candidates = (
            [Path(self.config_path).expanduser().resolve()]
            if self.config_path
            else [
                PROJECT_ROOT / ".vscode" / "mcp.json",
                PROJECT_ROOT.parent / ".vscode" / "mcp.json",
            ]
        )
        for path in candidates:
            if not path.is_file() and not self.config_path:
                continue
            with path.open(encoding="utf-8-sig") as handle:
                data = json.load(handle)
            if not isinstance(data, dict):
                raise TypeError("MCP configuration must be an object.")
            servers = data.get("servers", data.get("mcpServers", {}))
            if not isinstance(servers, dict):
                raise TypeError("MCP configuration needs a servers object.")
            entry = servers.get("playwright")
            if entry is None:
                continue
            if not isinstance(entry, dict):
                raise TypeError("The playwright MCP entry must be an object.")
            command, arguments, environment = (
                entry.get("command"),
                entry.get("args", []),
                entry.get("env", {}),
            )
            if entry.get("type", "stdio") != "stdio" or not isinstance(command, str):
                raise ValueError("The playwright MCP entry needs a stdio command.")
            if not isinstance(arguments, list) or not all(
                isinstance(value, str) for value in arguments
            ):
                raise ValueError("Playwright MCP args must be strings.")
            if not isinstance(environment, dict) or not all(
                isinstance(key, str) and isinstance(value, str)
                for key, value in environment.items()
            ):
                raise ValueError("Playwright MCP env must map strings to strings.")
            attached = {
                "--extension",
                "--cdp-endpoint",
                "--endpoint",
                "--port",
                "--config",
            }
            if any(value.split("=")[0] in attached for value in arguments) or any(
                environment.get(f"PLAYWRIGHT_MCP_{name}")
                for name in ("EXTENSION", "CDP_ENDPOINT", "ENDPOINT", "PORT", "CONFIG")
            ):
                raise ValueError("Itinerary research needs a locally launched browser session.")
            workspace = path.parent.parent if path.parent.name == ".vscode" else path.parent

            def expand(value: str, root: Path = workspace) -> str:
                """Resolve the selected workspace's path variable in launch values."""
                return value.replace("${workspaceFolder}", str(root))

            cwd = Path(expand(entry.get("cwd", str(workspace))))
            return {
                "command": expand(command),
                "args": [expand(value) for value in arguments] + ["--isolated", "--headless"],
                "env": {key: expand(value) for key, value in environment.items()},
                "cwd": str(cwd if cwd.is_absolute() else workspace / cwd),
            }
        raise ValueError("Configure a playwright stdio server or pass browser_mcp_config.")

    def _client(self):
        """Construct the lazy MCP client for the selected owned stdio connection."""
        try:
            from mcp import Client, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError as error:
            raise ImportError("Browser enrichment requires Thea's optional mcp extra.") from error
        return Client(
            stdio_client(StdioServerParameters(**self._configuration())),
            read_timeout_seconds=self.timeout_sec,
        )

    @staticmethod
    async def _call(client, name: str, arguments: dict):
        """Invoke a discovered browser tool and surface protocol errors safely."""
        result = await client.call_tool(name, arguments)
        if result.is_error:
            raise ValueError(f"Itinerary browser tool failed: {name}.")
        return result

    @staticmethod
    def _payload(result) -> dict:
        """Read structured or Markdown-wrapped browser evaluation results.

        Playwright versions return either structured content or JSON beneath
        the Result heading, so both forms feed the same evidence validation.
        """
        structured = result.structured_content
        if isinstance(structured, dict) and "results" in structured:
            return structured
        for block in result.content:
            text = getattr(block, "text", "")
            if "### Result\n" in text:
                text = text.split("### Result\n", 1)[1].split("\n### ", 1)[0].strip()
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict) and "results" in payload:
                return payload
        raise ValueError("Playwright returned unreadable search evidence.")

    @staticmethod
    def _evidence(payload: dict) -> list[dict]:
        """Validate search status and retain five distinct HTTP(S) source links."""
        if payload.get("status") == "blocked":
            raise ValueError("Browser search requires a human challenge; enrichment stopped.")
        if payload.get("status") != "ok":
            raise ValueError("Browser search returned an unsupported results page.")
        rows = payload.get("results")
        if not isinstance(rows, list):
            raise TypeError("Browser search results must be an array.")
        evidence, seen = [], set()
        for row in rows:
            if not isinstance(row, dict) or not all(
                isinstance(row.get(key), str) for key in ("title", "url", "snippet")
            ):
                raise ValueError("Browser search result fields must be strings.")
            url = urljoin("https://html.duckduckgo.com", row["url"])
            parts = urlsplit(url)
            if parts.hostname in {"duckduckgo.com", "html.duckduckgo.com"}:
                url = parse_qs(parts.query).get("uddg", [""])[0]
                parts = urlsplit(url)
            if parts.scheme not in {"http", "https"} or not parts.netloc or url in seen:
                continue
            seen.add(url)
            evidence.append(
                {
                    "title": row["title"][:300],
                    "url": url,
                    "snippet": row["snippet"][:1500],
                }
            )
            if len(evidence) == 5:
                break
        return evidence

    async def _search(self, query: str) -> list[dict]:
        """Navigate, evaluate result rows and close this search's browser session."""
        connection = self._client()
        from mcp import MCPError

        async with asyncio.timeout(self.timeout_sec), connection as client:
            names = {tool.name for tool in (await client.list_tools()).tools}
            required = {"browser_navigate", "browser_evaluate", "browser_close"}
            if not required <= names:
                raise ValueError("Playwright MCP is missing required browser tools.")
            try:
                parameters = urlencode({"q": " ".join(query.split()[:75])[:600]})
                await self._call(
                    client,
                    "browser_navigate",
                    {"url": f"https://html.duckduckgo.com/html/?{parameters}"},
                )
                result = await self._call(client, "browser_evaluate", {"function": _RESULT_SCRIPT})
                return self._evidence(self._payload(result))
            finally:
                try:
                    async with asyncio.timeout(5):
                        await self._call(client, "browser_close", {})
                except (
                    MCPError,
                    OSError,
                    TimeoutError,
                    ValueError,
                    ExceptionGroup,
                ) as error:
                    logger.warning("Itinerary browser cleanup failed (%s).", type(error).__name__)

    def search(self, query: str) -> list[dict]:
        """Run one bounded browser search on an owned worker event loop."""
        with ThreadPoolExecutor(max_workers=1) as executor:
            try:
                return executor.submit(lambda: asyncio.run(self._search(query))).result()
            except ExceptionGroup as error:
                cause: Exception = error
                while isinstance(cause, ExceptionGroup) and len(cause.exceptions) == 1:
                    cause = cause.exceptions[0]
                raise cause from None
