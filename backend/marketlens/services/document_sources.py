"""Documents the exchange already holds for a company: concall transcripts and investor presentations
attached to its announcements, and its annual reports. They are listed with their exchange time and
fetched into my library only when I ask (politely, one file a second, from NSE's own archive host)."""
from __future__ import annotations

import io
import zipfile
from datetime import timedelta

from ..db import duck
from ..providers.http import Blocked, FetchError
from ..providers.nse_filings import NseFilings, safe_link
from . import documents

MAX_PER_REQUEST = 6
MAX_ZIP_MEMBER = 150 * 1024 * 1024


def _in_library() -> dict[str, str]:
    return {r["source_url"]: r["id"] for r in duck.rows("SELECT id, source_url FROM documents WHERE source_url IS NOT NULL")}


def announcement_kind(category: str | None, subject: str | None, text: str | None) -> str | None:
    """Which announcements carry a document worth filing. A notice that a call WILL happen, or a link to
    its audio recording, is not a transcript."""
    blob = f"{subject or ''} {text or ''}".lower()
    if category == "concall" and "transcript" in blob:
        return "concall_transcript"
    if category == "presentation" or "investor presentation" in blob:
        return "presentation"
    return None


def available(isin: str, refresh_annual: bool = False) -> dict:
    """What can be fetched for this company, newest first, with what is already in the library."""
    have = _in_library()
    sec = duck.one("SELECT isin, name, nse_symbol FROM securities WHERE isin = ?", [isin]) or {}
    rows = duck.rows(
        "SELECT id, subject, text, category, broadcast_at, attachment_url FROM announcements "
        "WHERE isin = ? AND attachment_url IS NOT NULL AND category IN ('concall', 'presentation') "
        "ORDER BY broadcast_at DESC LIMIT 400", [isin])
    items = []
    for r in rows:
        kind = announcement_kind(r["category"], r["subject"], r["text"])
        link = safe_link(r["attachment_url"])
        if not kind or not link or not link.lower().endswith(".pdf"):
            continue
        items.append({"key": f"ann:{r['id']}", "kind": kind, "label": documents.DOC_TYPES[kind], "published_at": r["broadcast_at"],
                      "url": link, "detail": (r["text"] or r["subject"] or "")[:220], "doc_id": have.get(link),
                      "source": "NSE announcement"})
    annual: list[dict] = []
    annual_note = None
    symbol = sec.get("nse_symbol")
    if not symbol:
        annual_note = "Annual reports are listed for NSE-listed companies only."
    else:
        try:
            listed = NseFilings(listing_max_age=0 if refresh_annual else None).annual_reports(symbol)
        except Blocked:
            listed, annual_note = [], "NSE refused the annual-report list just now. Try again later; nothing is worked around."
        except FetchError as exc:
            listed, annual_note = [], f"The annual-report list could not be fetched ({str(exc)[:80]})."
        for a in listed:
            annual.append({"key": f"ar:{a['to_year']}", "kind": "annual_report", "label": f"Annual report FY{a['to_year'] % 100:02d}",
                           "published_at": a["broadcast_at"], "url": a["url"], "detail": a.get("size_label") or ("ZIP holding the PDF" if a["is_zip"] else ""),
                           "doc_id": have.get(a["url"]), "source": "NSE annual reports", "period_end": a["period_end"]})
    last_ann = duck.scalar("SELECT max(broadcast_at) FROM announcements WHERE isin = ?", [isin])
    return {"isin": isin, "company": sec.get("name"), "symbol": symbol, "items": items, "annual_reports": annual,
            "annual_note": annual_note, "announcements_to": last_ann,
            "note": None if rows else "No announcements with attachments are loaded for this company yet. Press Refresh on its page "
                                      "to load two years of exchange announcements, then come back."}


def _pdf_from_zip(data: bytes) -> tuple[bytes, str]:
    """The largest PDF inside an annual-report ZIP (guarded against oversized members)."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise documents.DocumentError("The exchange's ZIP file could not be opened.") from exc
    pdfs = [i for i in zf.infolist() if i.filename.lower().endswith(".pdf") and not i.is_dir()]
    if not pdfs:
        raise documents.DocumentError("The exchange's ZIP file holds no PDF.")
    best = max(pdfs, key=lambda i: i.file_size)
    if best.file_size > MAX_ZIP_MEMBER:
        raise documents.DocumentError("The PDF inside the exchange's ZIP file is too large for the library.")
    return zf.read(best), best.filename.rsplit("/", 1)[-1]


def fetch(isin: str, keys: list[str]) -> dict:
    """Download the chosen filings and file them. At most MAX_PER_REQUEST per call."""
    listing = available(isin)
    by_key = {i["key"]: i for i in [*listing["items"], *listing["annual_reports"]]}
    wanted = [by_key[k] for k in dict.fromkeys(keys) if k in by_key][:MAX_PER_REQUEST]
    client = NseFilings()
    added, skipped, errors = [], [], []
    for item in wanted:
        if item["doc_id"]:
            skipped.append({"key": item["key"], "reason": "already in the library", "doc_id": item["doc_id"]})
            continue
        try:
            path = client.document(item["url"])
            if path is None:
                errors.append({"key": item["key"], "reason": "the exchange no longer has this file"})
                continue
            data = path.read_bytes()
            name = path.name
            if name.lower().endswith(".zip"):
                data, name = _pdf_from_zip(data)
            doc = documents.add(
                data, name, isin=isin, doc_type=item["kind"], source="nse_annual_report" if item["kind"] == "annual_report" else "nse_announcement",
                source_url=item["url"], published_at=item["published_at"],
                period_end=item.get("period_end"), period_type="A" if item.get("period_end") else None)
            if doc.get("already") and not doc.get("source_url"):
                duck.cursor().execute("UPDATE documents SET source_url = ?, published_at = ? WHERE id = ?",
                                      [item["url"], item["published_at"], doc["id"]])
            added.append({"key": item["key"], "doc_id": doc["id"], "title": doc.get("display_title"), "pages": doc.get("pages"),
                          "status": doc.get("status"), "note": doc.get("note"), "already": bool(doc.get("already"))})
        except Blocked:
            errors.append({"key": item["key"], "reason": "NSE refused this download just now; try again later"})
            break
        except FetchError as exc:
            errors.append({"key": item["key"], "reason": f"download failed ({str(exc)[:80]})"})
        except documents.DocumentError as exc:
            errors.append({"key": item["key"], "reason": str(exc)})
    left = max(0, len(dict.fromkeys(keys)) - len(wanted))
    return {"added": added, "skipped": skipped, "errors": errors,
            "note": f"{left} more were left for the next request (at most {MAX_PER_REQUEST} at a time, to stay polite)." if left else None}


def previous_quarter_end(d):
    """The quarter end before a quarter end."""
    first = d.replace(day=1)
    prev_month_end = first - timedelta(days=1)
    back = prev_month_end.replace(day=1) - timedelta(days=40)
    month = ((back.month - 1) // 3 + 1) * 3
    nxt = back.replace(month=month % 12 + 1, year=back.year + (month == 12), day=1)
    return nxt - timedelta(days=1)
