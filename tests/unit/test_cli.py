"""CLI behavior tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from cloud_engineer_mcp import discovery
from cloud_engineer_mcp.cli import cli
from cloud_engineer_mcp.errors import CredentialError


def test_list_tools_reports_missing_credentials_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_accounts(*_: object, **__: object) -> list[object]:
        raise CredentialError(["aws"], "not logged in")

    monkeypatch.setattr(discovery, "discover_all", no_accounts)
    config = tmp_path / "config.yml"
    config.write_text("discovery:\n  enabled: true\n")

    result = CliRunner().invoke(cli, ["list-tools", "-c", str(config)])

    assert result.exit_code == 1
    assert "Error:" in result.output
    assert not isinstance(result.exception, CredentialError)  # no traceback
