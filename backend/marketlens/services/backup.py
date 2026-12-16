"""One-file backup and restore of everything that is mine.

The file is a zip:
* `app.sqlite`: watchlists, portfolios and their transactions, notes, saved screens, the journal, alerts,
  Market Pulse workspaces, valuations, strategies and settings (a consistent copy made with SQLite's backup API);
* `journal/`: journal screenshots;
* `templates/`: my Excel templates (the workbooks themselves; their settings are in `app.sqlite`);
* `imported/`: market data I imported myself (statements and KPI schedules from my files, tracker series I
  imported), which cannot be downloaded again;
* `manifest.json`: what is inside, with a SHA-256 of each part.
Exchange data (prices, filings) is not included: it is public and the app downloads it again.

Restore checks the file first (manifest, checksums, SQLite integrity), saves a safety backup of the current
data in `backups/`, then copies the backup in with SQLite's backup API (no file is swapped under a running
app). Imported statements go back through the normal upsert, so any value they change is revision-logged.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import sqlite3
import tempfile
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pandas as pd

from .. import config
from ..db import duck, sqlite
from . import journal

FORMAT = 1
APP = "market-lens"
SHOT_RE = re.compile(r"^journal/[0-9a-f]{32}\.(png|jpg|gif|webp)$")
TEMPLATE_RE = re.compile(r"^templates/[0-9a-f]{32}\.(xlsx|xlsm)$")
MAX_SIZE = 300 * 1024 * 1024
USER_TABLES = ["watchlists", "watchlist_items", "portfolios", "portfolio_txns", "journal_entries", "master_tracker", "notes",
               "saved_screens", "alerts", "workspaces", "valuation_snapshots", "strategies", "backtest_runs", "custom_kpis",
               "custom_ratios", "brands", "excel_templates", "settings"]


def _json_default(v):
    if isinstance(v, datetime | date):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, float) and v != v:
        return None
    return str(v)


def _sqlite_copy() -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "app.sqlite"
        dst = sqlite3.connect(path)
        sqlite.conn().backup(dst)
        dst.execute("PRAGMA journal_mode = DELETE")
        dst.close()
        return path.read_bytes()


def _imported() -> dict[str, list[dict]]:
    out = {
        "fundamentals": duck.rows("SELECT * FROM fundamentals WHERE source LIKE 'import:%' ORDER BY isin, period_end"),
        "fundamental_details": duck.rows("SELECT * FROM fundamental_details WHERE source LIKE 'import:%' ORDER BY isin, period_end"),
        "tracker_series": duck.rows("SELECT * FROM tracker_series WHERE origin = 'imported'"),
    }
    ids = [r["id"] for r in out["tracker_series"]]
    out["tracker_points"] = duck.rows("SELECT * FROM tracker_points WHERE series_id IN (SELECT unnest(?)) ORDER BY series_id, date",
                                      [ids]) if ids else []
    return out


def _templates_dir() -> Path:
    d = config.data_dir() / "documents" / "templates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _template_files() -> list[str]:
    """The stored workbooks of the templates in the list (a file nothing points at is not backed up)."""
    names = [r["stored"] for r in sqlite.query("SELECT stored FROM excel_templates ORDER BY id")]
    return [n for n in names if TEMPLATE_RE.match(f"templates/{n}") and (_templates_dir() / n).is_file()]


def counts_of(db: sqlite3.Connection) -> dict[str, int]:
    have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in USER_TABLES if t in have}


def create() -> tuple[bytes, str, dict]:
    """Build the backup file. Returns (bytes, suggested file name, manifest)."""
    parts: dict[str, bytes] = {"app.sqlite": _sqlite_copy()}
    for p in sorted(journal.shots_dir().glob("*")):
        name = f"journal/{p.name}"
        if SHOT_RE.match(name):
            parts[name] = p.read_bytes()
    for name in _template_files():
        parts[f"templates/{name}"] = (_templates_dir() / name).read_bytes()
    imported = _imported()
    for key, rows in imported.items():
        parts[f"imported/{key}.jsonl"] = "\n".join(json.dumps(r, default=_json_default) for r in rows).encode()
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "a.sqlite"
        p.write_bytes(parts["app.sqlite"])
        db = sqlite3.connect(p)
        counts = counts_of(db)
        db.close()
    manifest = {
        "app": APP, "format": FORMAT, "app_version": config.APP_VERSION,
        "created_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "counts": counts | {f"imported_{k}": len(v) for k, v in imported.items()} | {"journal_screenshots": sum(
            1 for k in parts if k.startswith("journal/")), "template_files": sum(1 for k in parts if k.startswith("templates/"))},
        "files": {k: hashlib.sha256(v).hexdigest() for k, v in parts.items()},
        "note": "Personal data: watchlists, portfolios, journal, notes, screens, alerts and settings. Keep it private.",
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        for k, v in parts.items():
            z.writestr(k, v)
    stamp = datetime.now(config.IST).strftime("%Y-%m-%d_%H%M")
    return buf.getvalue(), f"market-lens-backup_{stamp}.mlbackup.zip", manifest


def inspect(data: bytes) -> tuple[dict, dict[str, bytes]]:
    """Validate a backup file and return (manifest, parts). Raises ValueError with a plain reason."""
    if len(data) > MAX_SIZE:
        raise ValueError("The file is larger than any Market Lens backup could be.")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError("This is not a Market Lens backup (not a zip file).") from exc
    names = z.namelist()
    if "manifest.json" not in names or "app.sqlite" not in names:
        raise ValueError("This is not a Market Lens backup (manifest or database missing).")
    try:
        manifest = json.loads(z.read("manifest.json"))
    except ValueError as exc:
        raise ValueError("The backup's manifest is damaged.") from exc
    if manifest.get("app") != APP:
        raise ValueError("This file was not made by Market Lens.")
    if int(manifest.get("format", 0)) > FORMAT:
        raise ValueError("This backup was made by a newer version of Market Lens. Update the app first.")
    parts: dict[str, bytes] = {}
    for name in names:
        if name == "manifest.json":
            continue
        if name != "app.sqlite" and not SHOT_RE.match(name) and not TEMPLATE_RE.match(name) \
                and not re.match(r"^imported/[a-z_]+\.jsonl$", name):
            continue                              # anything unexpected is ignored, never extracted
        body = z.read(name)
        want = manifest.get("files", {}).get(name)
        if want and hashlib.sha256(body).hexdigest() != want:
            raise ValueError(f"The backup is damaged: {name} does not match its checksum.")
        parts[name] = body
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "check.sqlite"
        p.write_bytes(parts["app.sqlite"])
        try:
            db = sqlite3.connect(p)
            ok = db.execute("PRAGMA integrity_check").fetchone()[0]
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            manifest["counts_checked"] = counts_of(db)
            db.close()
        except sqlite3.DatabaseError as exc:
            raise ValueError("The backup's database is damaged.") from exc
        if ok != "ok":
            raise ValueError(f"The backup's database failed its integrity check: {ok}")
        if not {"settings", "watchlists"} <= tables:
            raise ValueError("The backup's database is not a Market Lens database.")
    return manifest, parts


def restore(data: bytes) -> dict:
    manifest, parts = inspect(data)
    # 1. Safety copy of what is here now.
    safety, name, _ = create()
    safety_path = config.data_dir() / "backups" / f"before-restore_{name}"
    safety_path.parent.mkdir(parents=True, exist_ok=True)
    safety_path.write_bytes(safety)
    # 2. My data: copied in page by page through SQLite's backup API, then brought up to the current schema.
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "restore.sqlite"
        p.write_bytes(parts["app.sqlite"])
        src = sqlite3.connect(p)
        dst = sqlite.conn()
        src.backup(dst)
        src.close()
    dst.executescript(Path(sqlite.__file__).with_name("schema_sqlite.sql").read_text())
    dst.commit()
    # 3. Journal screenshots.
    shots = 0
    for k, v in parts.items():
        if SHOT_RE.match(k):
            (journal.shots_dir() / k.split("/", 1)[1]).write_bytes(v)
            shots += 1
    # 3b. Excel templates (the rows came back with the database; these are the workbooks).
    templates = 0
    for k, v in parts.items():
        if TEMPLATE_RE.match(k):
            (_templates_dir() / k.split("/", 1)[1]).write_bytes(v)
            templates += 1
    # 4. Market data I imported myself, through the revision-logged upserts.
    restored = _restore_imported(parts)
    from . import search, snapshot

    if restored.get("fundamentals") or restored.get("fundamental_details"):
        snapshot.rebuild()
        search.invalidate()
    return {"restored": True, "manifest": manifest, "counts": counts_of(sqlite.conn()), "journal_screenshots": shots,
            "template_files": templates, "imported": restored, "safety_backup": str(safety_path)}


def _rows(parts: dict[str, bytes], key: str) -> list[dict]:
    body = parts.get(f"imported/{key}.jsonl")
    if not body:
        return []
    return [json.loads(line) for line in body.decode().splitlines() if line.strip()]


def _restore_imported(parts: dict[str, bytes]) -> dict:
    from ..ingest import market, store

    out: dict[str, int] = {}
    facts = _rows(parts, "fundamentals")
    if facts:
        df = pd.DataFrame(facts)
        res = store.upsert_facts(df)
        out["fundamentals"] = len(facts)
        out["fundamentals_changed"] = getattr(res, "changed", 0)
    details = _rows(parts, "fundamental_details")
    if details:
        store.upsert_details(pd.DataFrame(details))
        out["fundamental_details"] = len(details)
    series = _rows(parts, "tracker_series")
    cur = duck.cursor()
    for s in series:
        if not duck.scalar("SELECT count(*) FROM tracker_series WHERE id = ?", [s["id"]]):
            cols = [c for c in s if c in ("id", "name", "category", "unit", "frequency", "origin", "source", "status", "description",
                                          "links", "created_at", "updated_at")]
            cur.execute(f"INSERT INTO tracker_series ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})", [s[c] for c in cols])
    points = _rows(parts, "tracker_points")
    by: dict[str, list] = {}
    for pnt in points:
        by.setdefault(pnt["series_id"], []).append((date.fromisoformat(pnt["date"][:10]), pnt["value"]))
    for sid, pts in by.items():
        src = next((pnt["source"] for pnt in points if pnt["series_id"] == sid), "import")
        market.store_tracker_points(sid, pts, src, "imported")
    out["tracker_series"] = len(series)
    out["tracker_points"] = len(points)
    return out


def safety_backups() -> list[dict]:
    d = config.data_dir() / "backups"
    return [{"name": p.name, "size": p.stat().st_size, "modified": datetime.fromtimestamp(p.stat().st_mtime, UTC).isoformat()}
            for p in sorted(d.glob("*.mlbackup.zip"), key=lambda p: p.stat().st_mtime, reverse=True)] if d.exists() else []
