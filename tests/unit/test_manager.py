"""Tests for BackendManager startup and routing, using in-process fake backends."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from mcp.types import CallToolResult, TextContent, Tool

from cloud_engineer_mcp.backends.manager import BackendManager
from cloud_engineer_mcp.backends.process import BackendStatus
from cloud_engineer_mcp.backends.registry import ToolRegistry
from cloud_engineer_mcp.config import BackendConfig


class FakeBackend:
    def __init__(self, tool_names: list[str], start_delay: float = 0.0) -> None:
        self.start_delay = start_delay
        self.status = BackendStatus.STOPPED
        self.tools = [Tool(name=n, inputSchema={"type": "object"}) for n in tool_names]
        self.calls: list[str] = []

    async def start(self) -> None:
        await asyncio.sleep(self.start_delay)
        self.status = BackendStatus.READY

    async def stop(self) -> None:
        self.status = BackendStatus.STOPPED

    async def call_tool(
        self, name: str, arguments: dict[str, Any], progress_callback: Any = None
    ) -> CallToolResult:
        self.calls.append(name)
        return CallToolResult(content=[TextContent(type="text", text="ok")])


def _manager(backends: dict[str, FakeBackend]) -> BackendManager:
    configs = {bid: BackendConfig(display_name=bid, command="x") for bid in backends}
    return BackendManager(backends, configs, ToolRegistry())  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_start_all_registers_tools_from_every_backend() -> None:
    backends = {f"aws_acct{i:02d}": FakeBackend(["list_buckets"]) for i in range(12)}
    mgr = _manager(backends)

    results = await mgr.start_all()

    assert all(results.values()) and len(results) == 12
    assert mgr.registry.tool_count == 12


@pytest.mark.asyncio
async def test_route_tool_with_truncated_name_reaches_its_backend() -> None:
    tool = "get_resource_schema_information"
    backend = FakeBackend([tool])
    mgr = _manager({"aws_production": backend})
    await mgr.start_all()
    (ref,) = mgr.registry.all_refs()

    await mgr.route_tool_call(ref.namespaced_name, {})

    assert backend.calls == [tool]


@pytest.mark.asyncio
async def test_start_all_registers_in_config_order_regardless_of_startup_speed() -> None:
    # The embedding cache is keyed on the ordered tool-name list, so order must be stable.
    backends = {f"b{i}": FakeBackend(["t"], start_delay=d) for i, d in enumerate([0.03, 0.0, 0.01])}
    mgr = _manager(backends)

    await mgr.start_all()

    assert [r.namespaced_name for r in mgr.registry.all_refs()] == ["b0__t", "b1__t", "b2__t"]
