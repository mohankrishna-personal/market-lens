"""Process entry point:  python -m marketlens.serve

Environment (set by the Mac shell or scripts/dev.sh):
  ML_PORT         port on 127.0.0.1 (default 8765)
  ML_TOKEN        session token every /api request must carry (generated if absent)
  ML_PARENT_PID   pid to watch; this process exits by itself when that pid disappears
  ML_STATIC_DIR   folder with the built interface (optional)
  ML_MODE         app | dev
"""
from __future__ import annotations

import logging
import os
import secrets
import signal
import sys
import threading
import time

import uvicorn

from . import config


def _parent_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def watch_parent(pid: int) -> None:
    """No orphans: if the shell that launched us is gone, stop within a couple of seconds."""

    def loop() -> None:
        while True:
            time.sleep(1.0)
            if not _parent_alive(pid) or os.getppid() == 1 and os.environ.get("ML_MODE") == "app" and not _parent_alive(pid):
                logging.getLogger("marketlens").warning("parent process %s is gone; shutting down", pid)
                os.kill(os.getpid(), signal.SIGTERM)
                time.sleep(3.0)
                os._exit(0)

    threading.Thread(target=loop, name="ml-parent-watch", daemon=True).start()


def main() -> int:
    config.ensure_dirs()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    port = int(os.environ.get("ML_PORT", "8765"))
    token = os.environ.get("ML_TOKEN") or secrets.token_hex(32)
    os.environ["ML_TOKEN"] = token
    os.environ["ML_PORT"] = str(port)
    parent = os.environ.get("ML_PARENT_PID")
    if parent and parent.isdigit():
        watch_parent(int(parent))
    if os.environ.get("ML_MODE", "dev") == "dev":
        ui_port = os.environ.get("ML_UI_PORT", str(port))
        print(f"\n  Market Lens (development)\n  Open: http://127.0.0.1:{ui_port}/#token={token}\n", flush=True)

    from .app import app_from_env

    try:
        application = app_from_env()
    except Exception as exc:  # pragma: no cover
        print(f"Market Lens backend could not start: {exc}", file=sys.stderr, flush=True)
        return 1
    uvicorn.run(application, host="127.0.0.1", port=port, log_level="warning", access_log=False,
                timeout_graceful_shutdown=3)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
