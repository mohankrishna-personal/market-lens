"""Trade journal: setup, thesis, entry, stop, target, exit and review, with statistics by setup.

Screenshots are kept as files in `documents/journal/` (they go into the backup file) and served only
through the token-guarded API.
"""
from __future__ import annotations

import json
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

from .. import config
from ..calc import portfolio as P
from ..db import duck, sqlite

FIELDS = ("isin", "symbol", "portfolio_id", "direction", "status", "setup", "thesis", "entry_date", "entry_price", "quantity",
          "stop", "target", "exit_date", "exit_price", "exit_reason", "fees", "review", "grade", "tags")
NUMBERS = ("entry_price", "quantity", "stop", "target", "exit_price", "fees")
DATES = ("entry_date", "exit_date")
IMAGE_TYPES = {b"\x89PNG": ".png", b"\xff\xd8\xff": ".jpg", b"GIF8": ".gif", b"RIFF": ".webp"}
MAX_IMAGE = 8 * 1024 * 1024


class NotFound(LookupError):
    pass


def shots_dir() -> Path:
    d = config.data_dir() / "documents" / "journal"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _derive(r: dict) -> dict:
    """R-multiple, P&L and risk for one entry (None where the inputs are missing)."""
    entry, stop, target, exit_ = (P.dec(r.get(k)) for k in ("entry_price", "stop", "target", "exit_price"))
    qty = P.dec(r.get("quantity"))
    fees = P.dec(r.get("fees")) or Decimal(0)
    long = r.get("direction", "long") != "short"
    risk_ps = (entry - stop if long else stop - entry) if entry is not None and stop is not None else None
    reward_ps = (target - entry if long else entry - target) if entry is not None and target is not None else None
    r["risk_per_share"] = risk_ps if risk_ps and risk_ps > 0 else None
    r["risk_amount"] = risk_ps * qty if (risk_ps and risk_ps > 0 and qty) else None
    r["reward_risk"] = (reward_ps / risk_ps) if (reward_ps is not None and risk_ps and risk_ps > 0) else None
    r["r_multiple"] = P.r_multiple("long" if long else "short", entry, stop, exit_) if r.get("status") == "closed" else None
    if r.get("status") == "closed" and entry is not None and exit_ is not None and qty:
        r["pnl"] = ((exit_ - entry) if long else (entry - exit_)) * qty - fees
        r["return_pct"] = ((exit_ / entry - 1) * 100 * (1 if long else -1)) if entry else None
    else:
        r["pnl"] = None
        r["return_pct"] = None
    if r.get("entry_date") and r.get("exit_date"):
        try:
            r["days_held"] = (date.fromisoformat(r["exit_date"]) - date.fromisoformat(r["entry_date"])).days
        except ValueError:
            r["days_held"] = None
    else:
        r["days_held"] = None
    r["tags"] = json.loads(r["tags"]) if isinstance(r.get("tags"), str) and r["tags"] else (r.get("tags") or [])
    return r


def entries(status: str | None = None, setup: str | None = None) -> list[dict]:
    sql = "SELECT * FROM journal_entries"
    where, args = [], []
    if status:
        where.append("status = ?")
        args.append(status)
    if setup:
        where.append("setup = ?")
        args.append(setup)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY COALESCE(entry_date, created_at) DESC, id DESC"
    return [_derive(r) for r in sqlite.query(sql, args)]


def get(eid: int) -> dict:
    rows = sqlite.query("SELECT * FROM journal_entries WHERE id = ?", (eid,))
    if not rows:
        raise NotFound("No such journal entry.")
    return _derive(rows[0])


def _clean(body: dict, existing: dict | None = None) -> dict:
    from .company import resolve_id

    out = {**(existing or {}), **{k: v for k, v in body.items() if k in FIELDS}}
    if out.get("direction") not in ("long", "short"):
        out["direction"] = "long"
    if out.get("status") not in ("planned", "open", "closed"):
        out["status"] = "open"
    ident = (out.get("isin") or out.get("symbol") or "").strip()
    if ident:
        isin = resolve_id(ident)
        if isin:
            out["isin"] = isin
            sec = duck.one("SELECT nse_symbol, bse_code FROM securities WHERE isin = ?", [isin]) or {}
            out["symbol"] = sec.get("nse_symbol") or sec.get("bse_code") or ident.upper()
        else:
            out["isin"] = None
            out["symbol"] = ident.upper()[:30]
    for k in NUMBERS:
        if out.get(k) in (None, ""):
            out[k] = None
            continue
        v = P.dec(out[k])
        if v is None or v < 0:
            raise ValueError(f"{k.replace('_', ' ').capitalize()} must be a number (zero or more).")
        out[k] = P.plain(v)
    for k in DATES:
        if out.get(k):
            try:
                out[k] = date.fromisoformat(str(out[k])[:10]).isoformat()
            except ValueError as exc:
                raise ValueError(f"{k.replace('_', ' ').capitalize()} must be a date.") from exc
        else:
            out[k] = None
    if out["status"] == "closed" and (out.get("exit_price") is None or out.get("entry_price") is None):
        raise ValueError("A closed trade needs an entry price and an exit price.")
    if out.get("entry_date") and out.get("exit_date") and out["exit_date"] < out["entry_date"]:
        raise ValueError("The exit date is before the entry date.")
    if out.get("grade") and out["grade"] not in ("A", "B", "C", "D", "F"):
        out["grade"] = None
    tags = out.get("tags")
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    out["tags"] = json.dumps([str(t)[:30] for t in (tags or [])][:12])
    for k in ("setup", "thesis", "exit_reason", "review"):
        if out.get(k) is not None:
            out[k] = str(out[k])[:8000] if k in ("thesis", "review") else str(out[k]).strip()[:200]
    return out


def create(body: dict) -> dict:
    e = _clean(body)
    now = sqlite.utcnow()
    cols = list(FIELDS)
    eid = sqlite.execute(f"INSERT INTO journal_entries ({', '.join(cols)}, created_at, updated_at) VALUES "
                         f"({', '.join('?' for _ in cols)}, ?, ?)", [e.get(c) for c in cols] + [now, now])
    return get(eid)


def update(eid: int, body: dict) -> dict:
    old = sqlite.query("SELECT * FROM journal_entries WHERE id = ?", (eid,))
    if not old:
        raise NotFound("No such journal entry.")
    e = _clean(body, {k: old[0][k] for k in FIELDS})
    sqlite.execute(f"UPDATE journal_entries SET {', '.join(f'{c} = ?' for c in FIELDS)}, updated_at = ? WHERE id = ?",
                   [e.get(c) for c in FIELDS] + [sqlite.utcnow(), eid])
    return get(eid)


def delete(eid: int) -> None:
    e = get(eid)
    sqlite.execute("DELETE FROM journal_entries WHERE id = ?", (eid,))
    if e.get("screenshot"):
        (shots_dir() / e["screenshot"]).unlink(missing_ok=True)


def image_kind(data: bytes) -> str | None:
    for magic, ext in IMAGE_TYPES.items():
        if data.startswith(magic):
            if ext == ".webp" and data[8:12] != b"WEBP":
                return None
            return ext
    return None


def save_screenshot(eid: int, data: bytes) -> dict:
    e = get(eid)
    if len(data) > MAX_IMAGE:
        raise ValueError("The image is larger than 8 MB.")
    ext = image_kind(data)
    if ext is None:
        raise ValueError("Use a PNG, JPEG, GIF or WebP image.")
    name = f"{uuid.uuid4().hex}{ext}"
    (shots_dir() / name).write_bytes(data)
    if e.get("screenshot"):
        (shots_dir() / e["screenshot"]).unlink(missing_ok=True)
    sqlite.execute("UPDATE journal_entries SET screenshot = ?, updated_at = ? WHERE id = ?", (name, sqlite.utcnow(), eid))
    return get(eid)


def remove_screenshot(eid: int) -> dict:
    e = get(eid)
    if e.get("screenshot"):
        (shots_dir() / e["screenshot"]).unlink(missing_ok=True)
    sqlite.execute("UPDATE journal_entries SET screenshot = NULL, updated_at = ? WHERE id = ?", (sqlite.utcnow(), eid))
    return get(eid)


def screenshot_path(eid: int) -> Path | None:
    e = get(eid)
    name = e.get("screenshot")
    if not name or "/" in name or ".." in name:
        return None
    p = shots_dir() / name
    return p if p.is_file() else None


def stats() -> dict:
    all_entries = entries()
    closed = [{"setup": e.get("setup"), "pnl": e["pnl"], "r": e["r_multiple"]} for e in all_entries if e["status"] == "closed"]
    out = P.journal_stats(closed)
    out["open"] = sum(1 for e in all_entries if e["status"] == "open")
    out["planned"] = sum(1 for e in all_entries if e["status"] == "planned")
    out["without_stop"] = sum(1 for e in all_entries if e["status"] == "closed" and e["r_multiple"] is None)
    out["setups_known"] = sorted({e["setup"] for e in all_entries if e.get("setup")})
    return out
