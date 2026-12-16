"""Secrets in the macOS Keychain (login keychain), never in files, the database or git.

Uses the system `security` tool. Tests (and any non-Mac run) set MARKETLENS_SECRETS_FILE to a JSON file instead.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

SERVICE_PREFIX = "Market Lens"
SECURITY = "/usr/bin/security"


def _file() -> Path | None:
    p = os.environ.get("MARKETLENS_SECRETS_FILE")
    return Path(p) if p else None


def get(name: str) -> str | None:
    f = _file()
    if f is not None:
        try:
            return json.loads(f.read_text()).get(name)
        except (OSError, ValueError):
            return None
    try:
        out = subprocess.run([SECURITY, "find-generic-password", "-s", f"{SERVICE_PREFIX}: {name}", "-a", name, "-w"],
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None if out.returncode == 0 else None


def put(name: str, value: str) -> None:
    f = _file()
    if f is not None:
        data = {}
        try:
            data = json.loads(f.read_text())
        except (OSError, ValueError):
            pass
        data[name] = value
        f.write_text(json.dumps(data))
        return
    # -U updates an existing item. The value is passed as an argument to the system tool only (never logged or stored).
    out = subprocess.run([SECURITY, "add-generic-password", "-U", "-s", f"{SERVICE_PREFIX}: {name}", "-a", name, "-w", value],
                         capture_output=True, text=True, timeout=10)
    if out.returncode != 0:
        raise RuntimeError("The macOS Keychain refused to store the key: " + (out.stderr.strip() or f"code {out.returncode}"))


def delete(name: str) -> None:
    f = _file()
    if f is not None:
        try:
            data = json.loads(f.read_text())
            data.pop(name, None)
            f.write_text(json.dumps(data))
        except (OSError, ValueError):
            pass
        return
    subprocess.run([SECURITY, "delete-generic-password", "-s", f"{SERVICE_PREFIX}: {name}", "-a", name],
                   capture_output=True, text=True, timeout=10)
