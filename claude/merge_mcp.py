"""Merge the shared MCP server definitions into a Claude Code config file."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any


def merge(source: Path, target: Path) -> None:
    servers: dict[str, Any] = json.loads(source.read_text(encoding="utf-8")).get("mcpServers", {})
    # Invalid target JSON raises: the file holds account state and must not be replaced.
    config: dict[str, Any] = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}

    merged: dict[str, Any] = {}
    for name, spec in servers.items():
        server = dict(spec)
        if server.get("type") == "remote" or ("url" in server and "command" not in server):
            server["type"] = "http"
        merged[name] = server
    config["mcpServers"] = merged

    with tempfile.NamedTemporaryFile("w", dir=target.parent, delete=False, encoding="utf-8") as tmp:
        json.dump(config, tmp, indent=2)
    os.replace(tmp.name, target)


if __name__ == "__main__":
    merge(Path(sys.argv[1]), Path(sys.argv[2]))
