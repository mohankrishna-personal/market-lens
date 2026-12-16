"""My notes on a company: an investment thesis or observations, each dated, with an optional review date.

Stored in SQLite `notes` (personal data: included in the backup). Behind the same token guard as every
other /api route.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..db import duck, sqlite
from ..services.company import resolve_id

router = APIRouter(prefix="/api")

MAX_BODY = 20_000


def _isin(ident: str) -> str:
    isin = resolve_id(ident)
    if not isin:
        raise HTTPException(404, f"No security matches '{ident}'.")
    return isin


def _review(text: str | None) -> str | None:
    if not text:
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise HTTPException(422, "The review date must be a date such as 2027-03-31.") from exc


def _public(r: dict, today: str) -> dict:
    return {**r, "due": bool(r.get("review_on") and r["review_on"] <= today)}


class NoteBody(BaseModel):
    body: str = Field(..., min_length=1, max_length=MAX_BODY)
    review_on: str | None = None


@router.get("/company/{ident}/notes")
def notes_for(ident: str) -> dict:
    isin = _isin(ident)
    today = date.today().isoformat()
    rows = sqlite.query("SELECT id, isin, body, review_on, created_at, updated_at FROM notes WHERE isin = ? "
                        "ORDER BY created_at DESC, id DESC", (isin,))
    out = [_public(r, today) for r in rows]
    return {"isin": isin, "notes": out, "due": sum(1 for n in out if n["due"])}


@router.post("/company/{ident}/notes")
def notes_add(ident: str, body: NoteBody) -> dict:
    isin = _isin(ident)
    text = body.body.strip()
    if not text:
        raise HTTPException(422, "Write something first.")
    now = sqlite.utcnow()
    nid = sqlite.execute("INSERT INTO notes (isin, body, review_on, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                         (isin, text, _review(body.review_on), now, now))
    return notes_for(isin) | {"id": nid}


@router.put("/notes/{note_id}")
def notes_update(note_id: int, body: NoteBody) -> dict:
    rows = sqlite.query("SELECT isin FROM notes WHERE id = ?", (note_id,))
    if not rows:
        raise HTTPException(404, "That note no longer exists.")
    text = body.body.strip()
    if not text:
        raise HTTPException(422, "A note cannot be empty; delete it instead.")
    sqlite.execute("UPDATE notes SET body = ?, review_on = ?, updated_at = ? WHERE id = ?",
                   (text, _review(body.review_on), sqlite.utcnow(), note_id))
    return notes_for(rows[0]["isin"])


@router.delete("/notes/{note_id}")
def notes_delete(note_id: int) -> dict:
    rows = sqlite.query("SELECT isin FROM notes WHERE id = ?", (note_id,))
    if not rows:
        raise HTTPException(404, "That note no longer exists.")
    sqlite.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    return notes_for(rows[0]["isin"])


@router.get("/notes/due")
def notes_due() -> dict:
    """Notes whose review date has come, across all companies (for the dashboard)."""
    today = date.today().isoformat()
    rows = sqlite.query("SELECT id, isin, body, review_on, created_at, updated_at FROM notes WHERE review_on IS NOT NULL "
                        "AND review_on <= ? ORDER BY review_on, id", (today,))
    names = {}
    if rows:
        isins = sorted({r["isin"] for r in rows})
        names = {r["isin"]: r for r in duck.rows(
            f"SELECT isin, name, COALESCE(nse_symbol, bse_symbol, bse_code) AS symbol FROM securities WHERE isin IN ({', '.join('?' for _ in isins)})",
            isins)}
    return {"notes": [_public(r, today) | {"company": (names.get(r["isin"]) or {}).get("name"),
                                         "symbol": (names.get(r["isin"]) or {}).get("symbol")} for r in rows]}
