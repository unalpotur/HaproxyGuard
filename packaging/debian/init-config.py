#!/usr/bin/env python3
"""Fill empty initial credentials without replacing existing settings."""
import os
from pathlib import Path
import secrets


def initialize(path: Path):
    content = path.read_text(encoding="utf-8")
    lines = content.splitlines()
    for key in ("HG_ADMIN_KEY", "HG_DB_PASSWORD"):
        # Keep user-provided values, including comments and other settings.
        indices = [i for i, line in enumerate(lines) if line.startswith(key + "=")]
        if not indices:
            lines.append(key + "=" + secrets.token_hex(32))
        elif all(not lines[i].split("=", 1)[1].strip() for i in indices):
            lines[indices[-1]] = key + "=" + secrets.token_hex(32)
    os.chmod(path, 0o600)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    initialize(Path("/etc/haproxy-guard/control-plane.env"))
