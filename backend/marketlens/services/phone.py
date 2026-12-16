"""Phone access: the same app, opened in a phone's browser over the home Wi-Fi (decision 94).

Off by default and switched on only on the Mac. When on, a second listener serves the app on all network
interfaces at PORT (47820, or the next free port). Every /api request through it must carry the pairing key, a
long random secret kept in the macOS Keychain and handed to the phone as a QR code. The Mac's own per-launch
session token is not accepted there, and the pairing key is not accepted on the Mac's loopback listener. A few
routes are refused through the phone door (see BLOCKED). Repeated wrong keys from one address are refused for a
while. The listener shares the running app (no second database, no second job runner).
"""
from __future__ import annotations

import io
import logging
import re
import secrets as pysecrets
import socket
import subprocess
import threading
import time
from collections import deque
from collections.abc import MutableMapping
from dataclasses import dataclass, field
from typing import Any

from ..db import sqlite
from . import secrets

log = logging.getLogger("marketlens.phone")

PORT = 47820
KEY_NAME = "phone-pairing-key"
SETTING = "phone_access"
FAIL_LIMIT = 20                   # wrong keys from one address within FAIL_WINDOW seconds ...
FAIL_WINDOW = 600
LOCKOUT = 600                     # ... refuse that address for this long

# Refused through the phone door: personal-data export and restore, the phone settings themselves, things that act
# on the Mac's screen, and the AI engine's model management.
BLOCKED = [
    re.compile(r"^/api/backup"),
    re.compile(r"^/api/phone"),
    re.compile(r"^/api/native/"),
    re.compile(r"^/api/documents/[^/]+/open$"),
    re.compile(r"^/api/ai/(pull|model)$"),
]


@dataclass
class _State:
    server: object | None = None              # uvicorn.Server
    thread: threading.Thread | None = None
    port: int | None = None
    error: str | None = None
    key: str | None = None                    # cached from the Keychain
    caffeinate: subprocess.Popen | None = None
    clients: dict = field(default_factory=dict)          # ip -> {"ip", "agent", "first_seen", "last_seen", "requests"}
    failures: dict = field(default_factory=dict)         # ip -> deque of times
    locked: dict = field(default_factory=dict)           # ip -> until
    lock: threading.Lock = field(default_factory=threading.Lock)


_state = _State()


# ----------------------------------------------------------------------------- settings and key

def settings() -> dict:
    raw = sqlite.get_setting(SETTING) or {}
    return {"enabled": bool(raw.get("enabled")), "keep_awake": bool(raw.get("keep_awake", True))}


def _save(enabled: bool, keep_awake: bool) -> None:
    sqlite.set_setting(SETTING, {"enabled": enabled, "keep_awake": keep_awake})


def key(create: bool = False) -> str | None:
    if _state.key is None:
        _state.key = secrets.get(KEY_NAME)
    if _state.key is None and create:
        _state.key = pysecrets.token_urlsafe(32)               # 256 bits
        secrets.put(KEY_NAME, _state.key)
    return _state.key


def reset_key() -> str:
    """A new pairing key: every phone paired so far must scan the new code."""
    _state.key = pysecrets.token_urlsafe(32)
    secrets.put(KEY_NAME, _state.key)
    with _state.lock:
        _state.clients.clear()
    return _state.key


# ----------------------------------------------------------------------------- the listener

def listening_port() -> int | None:
    return _state.port if _state.server is not None and _state.error is None else None


def is_phone_request(scope: MutableMapping[str, Any]) -> bool:
    port = listening_port()
    server = scope.get("server")
    return port is not None and server is not None and len(server) > 1 and server[1] == port


def _free_port(start: int) -> int:
    for p in range(start, start + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("0.0.0.0", p))
                return p
            except OSError:
                continue
    raise OSError("no free port for phone access")


def start(app) -> dict:
    """Start the phone listener on the running app (no lifespan: the app is already running)."""
    import uvicorn

    if _state.server is not None:
        return status()
    key(create=True)
    try:
        port = _free_port(PORT)
    except OSError as exc:
        _state.error = str(exc)
        return status()
    config = uvicorn.Config(app, host="0.0.0.0", port=port, lifespan="off", log_level="warning", access_log=False,
                            timeout_graceful_shutdown=2)
    server = uvicorn.Server(config)
    _state.server, _state.port, _state.error = server, port, None
    thread = threading.Thread(target=_run, args=(server,), name="ml-phone-listener", daemon=True)
    _state.thread = thread
    thread.start()
    for _ in range(50):
        if getattr(server, "started", False) or _state.error:
            break
        time.sleep(0.05)
    if settings()["keep_awake"]:
        _keep_awake(True)
    log.info("phone access on port %s", port)
    return status()


def _run(server) -> None:
    try:
        server.run()
    except BaseException as exc:                    # noqa: BLE001 - shown on the Settings card
        _state.error = f"{type(exc).__name__}: {exc}"
        log.warning("phone listener stopped: %s", _state.error)


def stop() -> None:
    server, thread = _state.server, _state.thread
    if server is not None:
        server.should_exit = True                   # type: ignore[attr-defined]
    if thread is not None:
        thread.join(timeout=5)
    _state.server, _state.thread, _state.port = None, None, None
    _keep_awake(False)


def restore(app) -> None:
    """At launch: start again if it was left on."""
    if settings()["enabled"]:
        try:
            start(app)
        except Exception:                           # never stop the app for this
            log.exception("phone access could not start")


def set_enabled(app, enabled: bool, keep_awake: bool | None = None) -> dict:
    current = settings()
    keep = current["keep_awake"] if keep_awake is None else keep_awake
    _save(enabled, keep)
    if enabled:
        if _state.server is None:
            start(app)
        else:
            _keep_awake(keep)
    else:
        stop()
    return status()


def _keep_awake(on: bool) -> None:
    """`caffeinate -i -w <this pid>`: no idle sleep while the app runs (the display may still sleep)."""
    import os

    proc = _state.caffeinate
    if on and (proc is None or proc.poll() is not None):
        try:
            _state.caffeinate = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())],
                                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            _state.caffeinate = None
    if not on and proc is not None and proc.poll() is None:
        proc.terminate()
        _state.caffeinate = None


# ----------------------------------------------------------------------------- addresses and QR code

def addresses() -> list[dict]:
    """How a phone on the same network reaches this Mac: its Wi-Fi/Ethernet addresses and its local name."""
    out: list[dict] = []
    seen: set[str] = set()
    for iface in ("en0", "en1", "en2", "en3", "en4", "en5", "en6", "en7", "en8", "utun0", "utun1", "utun2", "utun3", "utun4"):
        try:
            ip = subprocess.run(["/usr/sbin/ipconfig", "getifaddr", iface], capture_output=True, text=True, timeout=2).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            ip = ""
        if ip and ip not in seen and re.fullmatch(r"\d+\.\d+\.\d+\.\d+", ip):
            seen.add(ip)
            kind = "Tailscale" if ip.startswith("100.") else "Wi-Fi or network"
            out.append({"host": ip, "kind": kind})
    try:
        name = subprocess.run(["/usr/sbin/scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        name = ""
    if name:
        out.append({"host": f"{name}.local", "kind": "This Mac's name on the network (works on most phones)"})
    return out


def pair_url(host: str | None = None) -> str | None:
    port = listening_port()
    k = key()
    if port is None or not k:
        return None
    host = host or next((a["host"] for a in addresses() if a["kind"] != "Tailscale"), None) or "127.0.0.1"
    return f"http://{host}:{port}/#token={k}"


def qr_svg(url: str) -> bytes:
    import segno

    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=6, border=2, dark="#111111", light="#ffffff")
    return buf.getvalue()


# ----------------------------------------------------------------------------- the door itself

def blocked(path: str) -> bool:
    return any(p.search(path) for p in BLOCKED)


def check(ip: str, sent: str, agent: str | None) -> str | None:
    """None when the request may pass; otherwise the reason it is refused."""
    now = time.time()
    with _state.lock:
        until = _state.locked.get(ip)
        if until and until > now:
            return "locked"
        k = key()
        if k and sent and pysecrets.compare_digest(sent.encode(), k.encode()):
            c = _state.clients.setdefault(ip, {"ip": ip, "agent": None, "first_seen": now, "last_seen": now, "requests": 0})
            c["agent"], c["last_seen"] = (agent or "")[:160] or c["agent"], now
            c["requests"] += 1
            return None
        fails = _state.failures.setdefault(ip, deque())
        fails.append(now)
        while fails and fails[0] < now - FAIL_WINDOW:
            fails.popleft()
        if len(fails) >= FAIL_LIMIT:
            _state.locked[ip] = now + LOCKOUT
            fails.clear()
            log.warning("phone access: %s refused for %d minutes after repeated wrong keys", ip, LOCKOUT // 60)
        return "key"


def _device(agent: str | None) -> str:
    a = agent or ""
    for needle, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android phone"), ("Macintosh", "Mac"), ("Windows", "Windows PC")):
        if needle in a:
            browser = "Chrome" if ("CriOS" in a or "Chrome" in a) else "Firefox" if ("FxiOS" in a or "Firefox" in a) else "Safari" if "Safari" in a else "browser"
            return f"{name}, {browser}"
    return "Unknown device"


def status() -> dict:
    s = settings()
    port = listening_port()
    with _state.lock:
        clients = sorted(_state.clients.values(), key=lambda c: -c["last_seen"])[:10]
        locked = [{"ip": ip, "until": until} for ip, until in _state.locked.items() if until > time.time()]
    return {
        "enabled": s["enabled"], "keep_awake": s["keep_awake"], "listening": port is not None, "port": port,
        "error": _state.error, "paired_key": bool(key()),
        "addresses": [{**a, "url": f"http://{a['host']}:{port}/"} for a in addresses()] if port else [],
        "clients": [{"ip": c["ip"], "device": _device(c["agent"]), "last_seen": c["last_seen"], "requests": c["requests"]}
                    for c in clients],
        "locked": locked, "awake": bool(_state.caffeinate is not None and _state.caffeinate.poll() is None),
        "blocked": ["backup and restore", "these phone settings", "opening files or notifications on the Mac",
                    "downloading or changing the AI model"],
    }
