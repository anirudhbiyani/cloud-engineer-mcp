"""Tests for backend package pre-installation."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from cloud_engineer_mcp import installer


def test_npm_install_finds_binary_of_scoped_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pkg_dir = tmp_path / "@azure" / "mcp"
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "package.json").write_text(json.dumps({"bin": {"azmcp": "dist/index.js"}}))

    def fake_run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        out = str(tmp_path) + "\n" if cmd[1:] == ["root", "-g"] else ""
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    bins = {"npm": "/usr/bin/npm", "azmcp": "/usr/local/bin/azmcp"}
    monkeypatch.setattr(installer.subprocess, "run", fake_run)
    monkeypatch.setattr(installer.shutil, "which", bins.get)

    assert installer.install_npm_package("@azure/mcp@latest") == "/usr/local/bin/azmcp"
