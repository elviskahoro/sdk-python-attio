"""Shared fixtures for the CodSpeed benchmarks.

The SDK runs end to end (request building, serialization, hooks, response
parsing) against an in-memory ``httpx.MockTransport``, so the benchmarks
measure the client's own CPU work and never touch the network.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from _bench_data import Router
from attio import SDK


@pytest.fixture
def make_sdk() -> Iterator[Callable[[Router], SDK]]:
    """Build an SDK whose sync and async clients answer from ``router``."""
    clients: list[Any] = []

    def factory(router: Router) -> SDK:
        async def async_router(request: httpx.Request) -> httpx.Response:
            return router(request)

        client = httpx.Client(transport=httpx.MockTransport(router))
        async_client = httpx.AsyncClient(transport=httpx.MockTransport(async_router))
        clients.append(client)
        return SDK(api_key="bench-key", client=client, async_client=async_client)

    yield factory
    for client in clients:
        client.close()
