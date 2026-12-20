"""Each HTTP client must keep its own selection state (context, provider filter, pins)."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from cloud_engineer_mcp.config import BackendConfig, CloudEngineerConfig
from cloud_engineer_mcp.server import GatewayComponents, create_server
from cloud_engineer_mcp.transport.http import AUTH_TOKEN_ENV, create_http_app

MOCK_BACKEND_SCRIPT = str(Path(__file__).parent.parent / "fixtures" / "mock_backend.py")


def _config() -> CloudEngineerConfig:
    cfg = CloudEngineerConfig()
    cfg.discovery.enabled = False
    cfg.selector.backend = "bm25"  # no model download
    cfg.selector.min_similarity = 0.0
    cfg.backends = {
        bid: BackendConfig(display_name=bid, command=sys.executable, args=[MOCK_BACKEND_SCRIPT])
        for bid in ("aws_mock", "az_mock")
    }
    return cfg


@pytest.mark.asyncio
@pytest.mark.timeout(60)
async def test_http_clients_have_independent_selection_state() -> None:
    os.environ.pop(AUTH_TOKEN_ENV, None)
    cfg = _config()
    components = await GatewayComponents.create(cfg)
    server, components = create_server(cfg, components)
    await components.startup()
    await components._startup_task

    uv = uvicorn.Server(
        uvicorn.Config(create_http_app(server, cfg), host="127.0.0.1", port=0, log_level="error")
    )
    serve_task = asyncio.create_task(uv.serve())
    while not uv.started:
        await asyncio.sleep(0.05)
    port = uv.servers[0].sockets[0].getsockname()[1]
    url = f"http://127.0.0.1:{port}/mcp"

    try:
        async with (
            streamablehttp_client(url) as (ra, wa, _),
            streamablehttp_client(url) as (rb, wb, _),
            ClientSession(ra, wa) as a,
            ClientSession(rb, wb) as b,
        ):
            await a.initialize()
            await b.initialize()
            await a.call_tool("set_context", {"context": "list things", "cloud_providers": ["aws"]})
            await b.call_tool(
                "set_context", {"context": "list things", "cloud_providers": ["azure"]}
            )

            names_a = [t.name for t in (await a.list_tools()).tools if t.name != "set_context"]
            names_b = [t.name for t in (await b.list_tools()).tools if t.name != "set_context"]

            assert names_a and all(n.startswith("aws_mock__") for n in names_a)
            assert names_b and all(n.startswith("az_mock__") for n in names_b)
    finally:
        uv.should_exit = True
        await serve_task
        await components.shutdown()
