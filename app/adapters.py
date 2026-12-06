"""Concrete adapters used by the application service."""
from __future__ import annotations

from typing import Any

from . import model


class HttpModelAdapter:
    """ModelPort implementation over the standard-library HTTP client."""

    def complete(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        messages: list[dict[str, str]],
        max_tokens: int,
        timeout: float,
    ) -> model.ModelResult:
        return model.complete(
            base_url=base_url,
            api_key=api_key,
            model=model,
            messages=messages,
            max_tokens=max_tokens,
            timeout=timeout,
        )

    def probe(self, base_url: str, api_key: str, timeout: float) -> None:
        model.probe(base_url, api_key, timeout)


class SqliteStoreAdapter:
    """Named adapter boundary for the existing SQLite Store implementation."""

    def __init__(self, store: Any):
        self.store = store

    def __getattr__(self, name: str) -> Any:
        return getattr(self.store, name)
