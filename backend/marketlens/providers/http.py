"""Polite HTTP: browser-like User-Agent, ~1 request/second/host, exponential back-off, disk cache.

A 403 is treated as "this host does not want automated access to that resource": the
request is not retried and no header or fingerprint tricks are attempted.
"""
from __future__ import annotations

import logging
import os
import random
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

from .. import config

log = logging.getLogger("marketlens.http")


class Blocked(Exception):
    """The host refused the request (HTTP 401/403)."""


class FetchError(Exception):
    """The request failed after all retries."""


def looks_like_html(data: bytes) -> bool:
    head = data[:300].lstrip().lower()
    return head.startswith(b"<!doctype") or head.startswith(b"<html") or head.startswith(b"<head")


class PoliteClient:
    def __init__(self, requests_per_second: float | None = None, max_attempts: int = 4):
        self.min_interval = 1.0 / (requests_per_second or config.REQUESTS_PER_SECOND)
        self.max_attempts = max_attempts
        self._next_allowed: dict[str, float] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()
        self._client = httpx.Client(
            headers={
                "User-Agent": config.USER_AGENT,
                "Accept": "*/*",
                "Accept-Language": "en-US,en;q=0.9",
            },
            follow_redirects=True,
            timeout=httpx.Timeout(40.0, connect=15.0),
        )
        self.request_count = 0

    def _host_lock(self, host: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(host, threading.Lock())

    def _wait_turn(self, host: str) -> None:
        with self._host_lock(host):
            now = time.monotonic()
            wait = self._next_allowed.get(host, 0.0) - now
            if wait > 0:
                time.sleep(wait)
            self._next_allowed[host] = time.monotonic() + self.min_interval

    def get(self, url: str, headers: dict | None = None) -> bytes | None:
        """Return the body, or None when the resource does not exist (HTTP 404)."""
        host = urlparse(url).netloc
        if os.environ.get("MARKETLENS_OFFLINE") == "1":
            raise FetchError(f"offline mode: {host} was not contacted")     # tests never touch the network
        last_error: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            self._wait_turn(host)
            self.request_count += 1
            try:
                resp = self._client.get(url, headers=headers)
            except httpx.HTTPError as exc:
                last_error = exc
                log.warning("network error %s (attempt %d): %s", url, attempt, exc)
            else:
                if resp.status_code == 200:
                    return resp.content
                if resp.status_code == 404:
                    return None
                if resp.status_code in (401, 403):
                    raise Blocked(f"{host} refused access ({resp.status_code}) to {url}")
                last_error = FetchError(f"HTTP {resp.status_code} for {url}")
                retry_after = resp.headers.get("Retry-After")
                if retry_after and retry_after.isdigit():
                    time.sleep(min(int(retry_after), 60))
            if attempt < self.max_attempts:
                time.sleep((2**attempt) + random.uniform(0, 0.5))
        raise FetchError(str(last_error))

    def fetch_cached(self, url: str, cache_path: Path, refresh: bool = False,
                     remember_missing: bool = False, reject_html: bool = True) -> Path | None:
        """Download once into the raw cache; later calls reuse the file. None when 404.

        With remember_missing, a 404 leaves a small marker so the same absent file
        (a market holiday, say) is not requested again.
        """
        if cache_path.exists() and cache_path.stat().st_size > 0 and not refresh:
            return cache_path
        marker = cache_path.with_suffix(cache_path.suffix + ".404")
        if remember_missing and marker.exists() and not refresh:
            return None
        body = self.get(url)
        if body is not None and reject_html and looks_like_html(body):
            body = None          # some hosts answer 200 with an error page when a file does not exist
        if body is None:
            if remember_missing:
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker.touch()
            return None
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_path.with_suffix(cache_path.suffix + f".tmp{os.getpid()}")
        tmp.write_bytes(body)
        tmp.replace(cache_path)
        return cache_path

    def close(self) -> None:
        self._client.close()


_shared: PoliteClient | None = None


def client() -> PoliteClient:
    global _shared
    if _shared is None:
        _shared = PoliteClient()
    return _shared
