"""Integration-test fixtures.

Expects a FalkorDB reachable at FALKOR_TEST_HOST:FALKOR_TEST_PORT
(defaults: localhost:6399). If unset, spins one up via testcontainers.

Running tests against a pre-started container is faster on a dev laptop —
`docker run -d --rm --name falkor-test -p 6399:6379 falkordb/falkordb:latest`.
CI still works via testcontainers because the env vars are absent there.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from app.falkor.client import FalkorClient


@pytest_asyncio.fixture(loop_scope="session")
async def falkor_client() -> AsyncIterator[FalkorClient]:
    host = os.environ.get("FALKOR_TEST_HOST")
    port_str = os.environ.get("FALKOR_TEST_PORT")

    container = None
    if host is None or port_str is None:
        from testcontainers.redis import RedisContainer  # type: ignore[import-untyped]
        container = RedisContainer(image="falkordb/falkordb:latest")
        container.with_exposed_ports(6379)
        container.start()
        host = container.get_container_host_ip()
        port_str = str(container.get_exposed_port(6379))

    client = FalkorClient(host=host, port=int(port_str))
    await client.connect()
    try:
        yield client
    finally:
        await client.close()
        if container is not None:
            container.stop()
