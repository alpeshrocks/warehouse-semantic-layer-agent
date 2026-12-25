"""Local and hosted models behind one call that returns JSON matching a schema."""

import json
import os
from typing import Any, Protocol

import httpx


class ModelError(Exception):
    """The model back end failed or returned nothing usable."""


class BackendDownError(ModelError):
    """The server is not there. This says nothing about the model's ability."""


class Model(Protocol):
    name: str

    async def complete(
        self, system: str, turns: list[dict[str, str]], schema: dict[str, Any]
    ) -> dict[str, Any]: ...


class Ollama:
    def __init__(
        self,
        name: str,
        *,
        seed: int = 0,
        temperature: float = 0.0,
        host: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.name = name
        self._options = {
            "seed": seed,
            "temperature": temperature,
            "num_ctx": 8192,
            "num_predict": 700,
        }
        url = host or os.environ.get("OLLAMA_URL", "http://localhost:11434")
        self._http = httpx.AsyncClient(base_url=url, timeout=180, transport=transport)

    async def complete(
        self, system: str, turns: list[dict[str, str]], schema: dict[str, Any]
    ) -> dict[str, Any]:
        body = {
            "model": self.name,
            "stream": False,
            "format": schema,
            "options": self._options,
            "messages": [{"role": "system", "content": system}, *turns],
        }
        try:
            response = await self._http.post("/api/chat", json=body)
        except httpx.HTTPError as error:
            raise BackendDownError(f"Ollama could not be reached: {error}") from error
        if response.is_error:
            raise BackendDownError(f"Ollama returned {response.status_code}: {response.text[:300]}")
        try:
            value = json.loads(response.json()["message"]["content"])
        except ValueError as error:
            raise ModelError("the reply was cut off before the JSON ended") from error
        if not isinstance(value, dict):
            raise ModelError("the reply was not a JSON object")
        return value


class Scripted:
    """Replays fixed replies. For tests only."""

    name = "scripted"

    def __init__(self, replies: list[dict[str, Any]]) -> None:
        self._replies = list(replies)
        self.seen: list[list[dict[str, str]]] = []

    async def complete(
        self, system: str, turns: list[dict[str, str]], schema: dict[str, Any]
    ) -> dict[str, Any]:
        self.seen.append(list(turns))
        if not self._replies:
            raise ModelError("the script has no more replies")
        return self._replies.pop(0)
