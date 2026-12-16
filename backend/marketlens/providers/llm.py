"""The AI engine. By default a model that runs on this Mac through Ollama: nothing leaves the machine.

The engine only writes words. It is never trusted with numbers: everything it returns goes through
`services/grounding.py`, which keeps a statement only when its figures are found in the cited sources.

`engine()` returns the object the services talk to; tests replace it with a scripted fake.
"""
from __future__ import annotations

import atexit
import json
import logging
import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from .. import config
from ..db import sqlite

log = logging.getLogger("marketlens.llm")

OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen3:8b"
# Models that fit an Apple-silicon Mac with 16 GB next to the app. Sizes are the download sizes.
SUGGESTED_MODELS = [
    {"name": "qwen3:8b", "size_gb": 5.2, "note": "Default. An 8-billion-parameter model at 4-bit: the best balance on 16 GB."},
    {"name": "qwen3.5:9b", "size_gb": 6.6, "note": "Newer and a little larger; slower, uses more memory."},
    {"name": "gemma3:4b", "size_gb": 3.4, "note": "Smaller and faster; weaker at long transcripts."},
]
OLLAMA_PATHS = ["/opt/homebrew/bin/ollama", "/usr/local/bin/ollama", "/Applications/Ollama.app/Contents/Resources/ollama"]
CONTEXT_TOKENS = 8192


class LLMUnavailable(Exception):
    """The engine cannot answer right now; the message says what to do, in plain words."""


@dataclass
class Reply:
    text: str
    model: str
    engine: str = "ollama"
    seconds: float = 0.0
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    truncated: bool = False


@dataclass
class _Pull:
    model: str
    status: str = "starting"
    completed: int = 0
    total: int = 0
    error: str | None = None
    done: bool = False
    started: float = field(default_factory=time.time)


def model_name() -> str:
    return str(sqlite.get_setting("ai_model", DEFAULT_MODEL) or DEFAULT_MODEL)


def find_ollama() -> str | None:
    for p in OLLAMA_PATHS:
        if Path(p).exists():
            return p
    return shutil.which("ollama")


class Ollama:
    name = "ollama"
    location = "on this Mac"

    def __init__(self) -> None:
        self._http = httpx.Client(base_url=OLLAMA_URL, timeout=httpx.Timeout(600.0, connect=2.0))
        self._lock = threading.Lock()            # one generation at a time: the model fills the GPU
        self._proc: subprocess.Popen | None = None
        self._pull: _Pull | None = None
        self._start_lock = threading.Lock()

    # ---- state
    def _version(self) -> str | None:
        try:
            r = self._http.get("/api/version", timeout=1.5)
            return r.json().get("version") if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None

    def _models(self) -> list[str]:
        try:
            r = self._http.get("/api/tags", timeout=3.0)
            return [m.get("name", "") for m in r.json().get("models", [])] if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            return []

    @staticmethod
    def _has(models: list[str], wanted: str) -> bool:
        return wanted in models or (":" not in wanted and f"{wanted}:latest" in models)

    def ensure_running(self) -> bool:
        """Start `ollama serve` as our own child if it is installed and not already running.
        The child lives in the app's process group, so it stops when the app quits."""
        if self._version():
            return True
        binary = find_ollama()
        if not binary or os.environ.get("MARKETLENS_OFFLINE") == "1":
            return False
        with self._start_lock:
            if self._version():
                return True
            if self._proc is None or self._proc.poll() is not None:
                logs = config.data_dir() / "logs"
                logs.mkdir(parents=True, exist_ok=True)
                out = open(logs / "ollama.log", "ab")  # noqa: SIM115 - kept open for the child's lifetime
                env = {**os.environ, "OLLAMA_HOST": "127.0.0.1:11434", "OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "q8_0"}
                try:
                    self._proc = subprocess.Popen([binary, "serve"], stdout=out, stderr=out, stdin=subprocess.DEVNULL, env=env)
                except OSError as exc:
                    log.warning("could not start ollama: %s", exc)
                    return False
                atexit.register(self.stop)
            for _ in range(40):
                if self._version():
                    return True
                time.sleep(0.25)
        return False

    def stop(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None

    def status(self, start: bool = False) -> dict:
        binary = find_ollama()
        if start and binary:
            self.ensure_running()
        version = self._version()
        models = self._models() if version else []
        wanted = model_name()
        ready = bool(version) and self._has(models, wanted)
        pull = self._pull
        if not binary and not version:
            state, message = "not_installed", ("The local AI engine (Ollama) is not installed on this Mac. Install it once, "
                                               "then come back: nothing else is needed.")
        elif not version:
            state, message = "not_running", "Ollama is installed but not running. Market Lens starts it when you use the assistant."
        elif not ready:
            state, message = "no_model", f"The model {wanted} has not been downloaded yet."
        else:
            state, message = "ready", f"{wanted} is ready. It runs on this Mac; nothing is sent anywhere."
        return {
            "engine": "ollama", "location": self.location, "state": state, "ready": ready, "message": message,
            "installed": bool(binary) or bool(version), "running": bool(version), "version": version, "model": wanted,
            "models": models, "suggested": SUGGESTED_MODELS, "started_by_app": self._proc is not None and self._proc.poll() is None,
            "install_command": "brew install ollama",
            "pull": None if pull is None else {"model": pull.model, "status": pull.status, "completed": pull.completed,
                                               "total": pull.total, "error": pull.error, "done": pull.done},
            "cloud": {"available": False, "note": "No cloud model is configured. Everything runs on this Mac."},
        }

    # ---- model download (only when I press the button)
    def pull(self, model: str) -> dict:
        if self._pull is not None and not self._pull.done:
            return self.status()
        if not self.ensure_running():
            raise LLMUnavailable("Ollama is not installed or could not be started.")
        self._pull = _Pull(model=model)
        state = self._pull

        def run() -> None:
            try:
                with self._http.stream("POST", "/api/pull", json={"model": model, "stream": True}, timeout=None) as r:
                    for line in r.iter_lines():
                        if not line:
                            continue
                        try:
                            msg = json.loads(line)
                        except ValueError:
                            continue
                        if msg.get("error"):
                            state.error = str(msg["error"])[:300]
                            break
                        state.status = msg.get("status", state.status)
                        if msg.get("total"):
                            state.total, state.completed = int(msg["total"]), int(msg.get("completed") or 0)
            except httpx.HTTPError as exc:
                state.error = f"The download stopped: {exc}"[:300]
            state.done = True
            if not state.error:
                state.status = "success"

        threading.Thread(target=run, name="ml-ollama-pull", daemon=True).start()
        return self.status()

    # ---- generation
    def chat(self, system: str, user: str, schema: dict | None = None, max_tokens: int = 900, temperature: float = 0.0) -> Reply:
        if not self.ensure_running():
            raise LLMUnavailable(self.status()["message"])
        model = model_name()
        if not self._has(self._models(), model):
            raise LLMUnavailable(f"The model {model} has not been downloaded yet. Download it in Settings → AI assistant.")
        body: dict = {
            "model": model, "stream": False, "think": False, "keep_alive": "15m",
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": {"temperature": temperature, "num_ctx": CONTEXT_TOKENS, "num_predict": max_tokens, "seed": 7},
        }
        if schema is not None:
            body["format"] = schema
        started = time.time()
        with self._lock:
            try:
                r = self._http.post("/api/chat", json=body)
            except httpx.HTTPError as exc:
                raise LLMUnavailable(f"The local model did not answer ({type(exc).__name__}). Try again.") from exc
        if r.status_code != 200:
            detail = ""
            try:
                detail = str(r.json().get("error", ""))[:200]
            except ValueError:
                pass
            if "think" in detail.lower():                 # a model without a thinking switch
                body.pop("think", None)
                with self._lock:
                    r = self._http.post("/api/chat", json=body)
            if r.status_code != 200:
                raise LLMUnavailable(f"The local model returned an error ({r.status_code}). {detail}".strip())
        data = r.json()
        return Reply(text=(data.get("message") or {}).get("content", ""), model=model, engine="ollama",
                     seconds=round(time.time() - started, 1), prompt_tokens=data.get("prompt_eval_count"),
                     output_tokens=data.get("eval_count"), truncated=data.get("done_reason") == "length")


_engine: Ollama | None = None
_override = None


def engine():
    """The engine in use. `set_engine` lets tests (and a future licensed cloud engine) replace it."""
    global _engine
    if _override is not None:
        return _override
    if _engine is None:
        _engine = Ollama()
    return _engine


def set_engine(obj) -> None:
    global _override
    _override = obj


def shutdown() -> None:
    if _engine is not None:
        _engine.stop()


def parse_json(text: str) -> dict | None:
    """The JSON object in a model reply (tolerates a code fence or words around it). None if there is none."""
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[4:] if t.lower().startswith("json") else t
    try:
        out = json.loads(t)
        return out if isinstance(out, dict) else None
    except ValueError:
        pass
    start, end = t.find("{"), t.rfind("}")
    if 0 <= start < end:
        try:
            out = json.loads(t[start:end + 1])
            return out if isinstance(out, dict) else None
        except ValueError:
            return None
    return None
