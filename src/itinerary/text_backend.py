"""Provide structured text generation for optional itinerary web enrichment.

The adapter calls an explicitly selected endpoint. It does not read documents
or participate in loading generated HTML.
"""

from __future__ import annotations

import json
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class StructuredTextBackend(Protocol):
    """Isolate enrichment generation from browser evidence and itinerary updates."""

    def generate_object(self, instructions: str, text: str, *, schema: dict | None = None) -> dict:
        """Map evidence into a JSON object under the supplied task instructions."""
        ...


class OpenAICompatibleTextBackend:
    """Send structured-generation requests to a caller-selected chat endpoint."""

    def __init__(self, model, base_url="http://localhost:1234/v1", api_key=None, timeout_sec=120):
        """Validate the model ID and timeout, then store the endpoint settings."""
        if not isinstance(model, str) or not model.strip():
            raise ValueError("model must not be empty.")
        if timeout_sec <= 0:
            raise ValueError("timeout_sec must be positive.")
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_sec = timeout_sec

    def generate_object(self, instructions: str, text: str, *, schema: dict | None = None) -> dict:
        """Send task/evidence messages and decode a completed JSON-object response.

        Response-shape, completion-status and JSON-syntax checks precede domain
        validation of the returned fields.
        """
        payload = {
            "model": self.model,
            "temperature": 0,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "structured_response",
                    "schema": (
                        schema
                        if schema is not None
                        else {"type": "object", "additionalProperties": True}
                    ),
                },
            },
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": text},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout_sec) as response:
                result = json.load(response)
        except (HTTPError, URLError) as error:
            raise ValueError("Itinerary text endpoint request failed.") from error
        try:
            choice = result["choices"][0]
            if choice.get("finish_reason") not in {None, "stop"}:
                raise ValueError(
                    f"Itinerary response was incomplete (finish_reason={choice['finish_reason']})."
                )
            value = json.loads(choice["message"]["content"])
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as error:
            raise ValueError("Itinerary endpoint did not return valid JSON.") from error
        if not isinstance(value, dict):
            raise TypeError("Itinerary endpoint must return a JSON object.")
        return value
