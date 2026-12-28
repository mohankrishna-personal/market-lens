"""Document library: my annual reports, presentations and concall transcripts.

A PDF is stored under documents/library/, its text is read on this Mac (PDFium), each page is cut
into passages, and the passages are indexed with DuckDB full-text search. Nothing is uploaded.

Filing (company, type, period) is recognised from the file name and the first pages; what it matched
is kept as evidence and shown, and I can correct it. A PDF without selectable text (a scan) is stored
and labelled as not searchable: nothing is guessed from it.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import struct
import threading
import zlib
from datetime import date, datetime, timedelta
from pathlib import Path

from .. import config
from ..calc.periods import fiscal_label
from ..db import duck

log = logging.getLogger("marketlens.documents")

MAX_BYTES = 120 * 1024 * 1024
MAX_PAGES = 2500
DOC_TYPES = {
    "concall_transcript": "Concall transcript",
    "annual_report": "Annual report",
    "presentation": "Investor presentation",
    "results": "Results",
    "other": "Other",
}
CHUNK_TARGET = 900
CHUNK_MAX = 1400

_pdf_lock = threading.Lock()          # PDFium is not thread-safe
_index_lock = threading.Lock()
_fts_state: dict = {"loaded": None}


class DocumentError(Exception):
    """A message that can be shown to me as it is."""


def library_dir() -> Path:
    d = config.data_dir() / "documents" / "library"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ----------------------------------------------------------------------------- reading a PDF

def clean_text(text: str) -> str:
    """Tidy extracted text without changing its words or numbers."""
    t = text.replace("\r\n", "\n").replace("\r", "\n")
    t = t.replace("￾", "-").replace("­", "").replace(" ", " ").replace("\x00", "")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r" ?\n ?", "\n", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def read_pdf(data: bytes) -> list[str]:
    """The text of each page. Raises DocumentError for a file that is not a readable PDF."""
    import pypdfium2 as pdfium

    if not data.lstrip()[:5].startswith(b"%PDF"):
        raise DocumentError("This file is not a PDF. The library takes PDF files (annual reports, presentations, transcripts).")
    with _pdf_lock:
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as exc:
            if "password" in str(exc).lower():
                raise DocumentError("This PDF is password-protected. Save an unprotected copy and add that.") from exc
            raise DocumentError("This PDF could not be opened (it may be damaged).") from exc
        try:
            n = len(pdf)
            if n > MAX_PAGES:
                raise DocumentError(f"This PDF has {n:,} pages; the library takes up to {MAX_PAGES:,}.")
            pages = []
            for i in range(n):
                page = pdf[i]
                try:
                    textpage = page.get_textpage()
                    try:
                        pages.append(clean_text(textpage.get_text_range()))
                    finally:
                        textpage.close()
                except pdfium.PdfiumError:
                    pages.append("")
                finally:
                    page.close()
            return pages
        finally:
            pdf.close()


def _png(rgb: bytes, width: int, height: int) -> bytes:
    """A minimal PNG writer for 8-bit RGB rows (keeps Pillow out of the dependencies)."""
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    stride = width * 3
    raw = b"".join(b"\x00" + rgb[y * stride:(y + 1) * stride] for y in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def page_image(doc_id: str, page: int, scale: float = 1.6) -> bytes:
    """One page of the stored PDF as a PNG, so a citation can be checked against the page itself."""
    import pypdfium2 as pdfium

    doc = get(doc_id)
    if doc is None:
        raise DocumentError("That document is not in the library.")
    path = library_dir() / doc["stored_name"]
    if not path.exists():
        raise DocumentError("The stored file for this document is missing.")
    with _pdf_lock:
        pdf = pdfium.PdfDocument(str(path))
        try:
            if page < 1 or page > len(pdf):
                raise DocumentError("That page does not exist in this document.")
            pg = pdf[page - 1]
            try:
                bitmap = pg.render(scale=max(0.5, min(scale, 3.0)), rev_byteorder=True, prefer_bgrx=False)
                try:
                    arr = bitmap.to_numpy()
                    h, w = arr.shape[0], arr.shape[1]
                    return _png(arr[:, :, :3].tobytes(), w, h)
                finally:
                    bitmap.close()
            finally:
                pg.close()
        finally:
            pdf.close()


# ----------------------------------------------------------------------------- passages

_SPEAKER = re.compile(r"^((?:Mr|Ms|Mrs|Dr|Shri|Smt|Sh|Prof)\.? )?([A-Z][A-Za-z.'\-]*(?: [A-Z][A-Za-z.'\-]*){0,4}):\s+\S")
_NOT_SPEAKERS = {"note", "disclaimer", "source", "management", "moderator and", "q", "a", "question", "answer", "subject", "ref",
                 "sub", "date", "to", "from", "cin", "tel", "email", "website", "page"}


def repeated_lines(pages: list[str]) -> set[str]:
    """Header and footer lines: the same line (digits aside) on more than half of the pages."""
    if len(pages) < 4:
        return set()
    counts: dict[str, int] = {}
    for text in pages:
        lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
        for ln in {re.sub(r"\d+", "#", x) for x in lines[:3] + lines[-3:]}:
            if 3 <= len(ln) <= 120:
                counts[ln] = counts.get(ln, 0) + 1
    return {ln for ln, c in counts.items() if c > len(pages) / 2}


def management_names(pages: list[str]) -> set[str]:
    """Surnames and full names listed under MANAGEMENT on a transcript's first pages."""
    head = "\n".join(pages[:3])
    m = re.search(r"(?is)\b(?:management(?:\s+(?:participants?|team|representatives?|members?|attendees|personnel|panel))?|"
                  r"(?:corporate|company)\s+(?:participants?|representatives?))\s*[:\-–](.+?)"
                  r"(?:\n\s*(?:moderator|analysts?|participants?|q\s*&\s*a)\b|\Z)", head)
    names: set[str] = set()
    if m:
        # A name stays on its line ("Mr. Ronak Morbia" / "Chairman ..."), unless only its first word is there.
        for person in re.findall(r"\b(?:MR|MS|MRS|DR|SHRI|SMT)\b\.?[ \t]+([A-Z][A-Za-z.'\-]+(?:[ \t]+[A-Z][A-Za-z.'\-]+){1,3}|[A-Z][A-Za-z.'\-]+\s+[A-Z][A-Za-z.'\-]+)",
                                 m.group(1), flags=re.I):
            names.add(" ".join(person.split()).lower())
    return names


def speaker_labels(pages: list[str], management: set[str] | None = None) -> set[str]:
    """Names that open a line as 'Name:' at least twice in the document (or are management or the moderator).
    A one-off 'Operating Margin: 24%' is therefore not taken for a speaker."""
    counts: dict[str, int] = {}
    for text in pages:
        for ln in text.split("\n"):
            m = _SPEAKER.match(ln.strip())
            if m and (m.group(2).lower() not in _NOT_SPEAKERS or m.group(2).lower() == "management") and len(m.group(2)) >= 3:
                counts[m.group(2).strip()] = counts.get(m.group(2).strip(), 0) + 1
    known = management or set()
    return {name for name, c in counts.items() if c >= 2 or name.lower().startswith("moderator") or name.lower() in known}


def label_speakers(pages: list[str]) -> list[str]:
    """Transcripts that put the speaker's name on a line of its own, without a colon, in the usual "Name: words" form.
    Left alone when the moderator is already labelled with a colon."""
    lines = [[ln.strip() for ln in t.split("\n")] for t in pages]
    if sum(ln.lower() == "moderator" for page in lines for ln in page) < 2 or any(re.match(r"moderator:\s", ln, re.I) for page in lines for ln in page):
        return pages
    drop = repeated_lines(pages)
    known = management_names(pages) | analyst_names(pages) | {"moderator", "operator"}
    counts: dict[str, int] = {}
    for page in lines:
        for ln in page:
            if re.fullmatch(r"[A-Z][A-Za-z.'\-]+(?: [A-Z][A-Za-z.'\-]*){1,3}", ln) and not re.search(r"\b(?:limited|ltd|capital|call)\b", ln, re.I):
                counts[ln.lower()] = counts.get(ln.lower(), 0) + 1
    known |= {n for n, c in counts.items() if c >= 3}
    out, waiting = [], None
    for page in lines:
        built: list[str] = []
        for ln in page:
            if re.sub(r"\d+", "#", ln) in drop or not ln:
                built.append(ln)
            elif ln.lower() in known:
                waiting = ln
            else:
                built.append(f"{waiting}: {ln}" if waiting else ln)
                waiting = None                                # a name at the foot of a page labels the top of the next
        out.append("\n".join(built))
    return out


def _wrap(text: str, width: int) -> list[str]:
    """Cut an over-long run at spaces, never inside a word or a number."""
    out = []
    while len(text) > width:
        cut = text.rfind(" ", 0, width)
        cut = cut if cut > width // 2 else width
        out.append(text[:cut].strip())
        text = text[cut:].strip()
    if text:
        out.append(text)
    return out


def _pieces(para: str) -> list[str]:
    if len(para) <= CHUNK_MAX:
        return [para]
    pieces: list[str] = []
    cur = ""
    for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(])", para):
        for part in _wrap(sent, CHUNK_MAX):
            if cur and len(cur) + len(part) + 1 > CHUNK_TARGET:
                pieces.append(cur)
                cur = part
            else:
                cur = (cur + " " + part).strip()
    if cur:
        pieces.append(cur)
    return pieces


def chunk_page(text: str, drop: set[str] | None = None, speakers: set[str] | None = None) -> list[dict]:
    """Cut one page into passages of about CHUNK_TARGET characters at paragraph, speaker or sentence ends."""
    paras: list[tuple[str | None, str]] = []
    buf: list[str] = []
    speaker: str | None = None
    buf_speaker: str | None = None

    def flush() -> None:
        if buf:
            paras.append((buf_speaker, " ".join(buf)))
            buf.clear()

    for raw in text.split("\n"):
        ln = raw.strip()
        if drop and re.sub(r"\d+", "#", ln) in drop:
            continue
        if not ln:
            flush()
            continue
        m = _SPEAKER.match(ln)
        if m and (m.group(2).strip() in speakers if speakers is not None else
                  m.group(2).lower() not in _NOT_SPEAKERS and len(m.group(2)) >= 3):
            flush()
            speaker = m.group(2).strip()
        if not buf:
            buf_speaker = speaker
        buf.append(ln)
    flush()
    out: list[dict] = []
    acc = ""
    acc_speaker: str | None = None
    for who, para in paras:
        for piece in _pieces(para):
            turn = bool(acc) and who != acc_speaker
            if acc and (len(acc) + len(piece) + 1 > CHUNK_TARGET or turn):      # a passage has one speaker
                out.append({"text": acc, "speaker": acc_speaker})
                acc = ""
            if not acc:
                acc_speaker = who
            acc = (acc + "\n" + piece).strip()
    if acc:
        out.append({"text": acc, "speaker": acc_speaker})
    return [c for c in out if len(c["text"]) >= 2]


def analyst_names(pages: list[str]) -> set[str]:
    """People the moderator introduces as asking a question ("the line of Ravi Shah from ABC Securities")."""
    names: set[str] = set()
    head = "\n".join(pages[:5])
    listed = re.search(r"(?is)\b(?:q\s*&\s*a|analyst|investor)s?\s+participants?\s*:(.+)", head)
    if listed:                                                # "1 Agastya Dave : CAO Capital."
        names |= {n.strip().lower() for n in re.findall(r"(?m)^\s*\d{1,2}[.)]?\s+([A-Z][A-Za-z.'\-]+(?: [A-Z][A-Za-z.'\-]*){0,3})\s*:\s*\S", listed.group(1))}
    for text in pages:
        flat = " ".join(text.split())
        for m in re.finditer(r"(?:line of|question (?:is|comes) from(?: the line of)?)\s+(?:Mr\.?|Ms\.?|Mrs\.?|Dr\.?)?\s*"
                             r"([A-Z][A-Za-z.'\-]+(?: [A-Z][A-Za-z.'\-]+){0,3}?)\s+(?:from|with|of)\b", flat):
            names.add(m.group(1).strip().lower())
    return names


def same_person(a: str, b: str) -> bool:
    a, b = a.lower().strip(), b.lower().strip()
    return a == b or a in b or b in a or a.split()[-1] == b.split()[-1]


def named_as(speaker: str, names: set[str]) -> bool:
    """Stricter than `same_person`: a shared surname is not enough (an analyst can be a Mehta too); the first names must agree as well."""
    a = re.sub(r"^(?:mr|ms|mrs|dr|shri|smt|prof)\.?\s+", "", speaker.lower().strip()).split()
    for name in names:
        b = name.lower().split()
        if not a or not b:
            continue
        if a == b or (len(a) == 1 and a[0] in b) or (len(b) == 1 and b[0] in a):
            return True
        if a[-1] == b[-1] and (a[0][:3] == b[0][:3] or set(a[:-1]) & set(b[:-1]) or (min(len(a[0].strip(".")), len(b[0].strip("."))) == 1 and a[0][0] == b[0][0])):
            return True                                       # Vik / Vikas Thapar, V. Ravi / Vantaram Ravi Kumar
    return False


def role_of(speaker: str | None, management: set[str], analysts: set[str] | None = None) -> str | None:
    """management | analyst | moderator, or None when the transcript does not let us tell."""
    if not speaker:
        return None
    low = speaker.lower()
    if low.startswith("moderator") or low == "operator":
        return "moderator"
    if low == "management":                                   # some transcripts name nobody: "Management: Yes, we are on track"
        return "management"
    if any(same_person(low, n) for n in management):
        return "management"
    if analysts and any(same_person(low, n) for n in analysts):
        return "analyst"
    if management and analysts is None:
        return "analyst"
    if analysts:
        return "management"        # a repeated speaker the moderator never introduced as a questioner
    return "analyst" if management else None


# ----------------------------------------------------------------------------- automatic filing

TYPE_RULES: list[tuple[str, str]] = [
    ("concall_transcript", r"transcript|earnings\s+(?:conference\s+)?call|conference\s+call|con\.?\s?call|analysts?\s+(?:call|meet)|media\s*&\s*analyst"),
    ("annual_report", r"annual\s+report|integrated\s+(?:annual\s+)?report"),
    ("presentation", r"(?:investor|earnings|results|analyst|corporate)\s+presentation|investor\s+update|earnings\s+update"),
    ("results", r"(?:un)?audited\s+financial\s+results|statement\s+of\s+(?:un)?audited|financial\s+results\s+for\s+the"),
]
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august", "september",
                                      "october", "november", "december"], 1)}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})


def guess_type(filename: str, head: str, pages: int = 0) -> tuple[str, str | None]:
    """(type, evidence). The file name is trusted first, then the first pages."""
    name = re.sub(r"[_\-.]+", " ", filename.lower())
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)
    for where, text in (("the file name", name), ("the first pages", head.lower()[:6000])):
        hits = [(m.start(), kind, m.group(0)) for kind, pattern in TYPE_RULES for m in [re.search(pattern, text)] if m]
        if hits:
            if where == "the first pages" and pages >= 80 and any(k == "annual_report" for _, k, _ in hits):
                kind, word = next((k, w) for _, k, w in hits if k == "annual_report")
            else:
                _, kind, word = min(hits)
            return kind, f"'{' '.join(word.split())}' in {where}"
    return "other", None


def _month_end(year: int, month: int) -> date:
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return nxt - timedelta(days=1)


def _fy_end_year(a: str, b: str | None) -> int | None:
    """'27' -> 2027; '2027' -> 2027; ('2026', '27') or ('2026', '2027') -> 2027."""
    try:
        first = int(a)
        if b:
            second = int(b)
            if second < 100:
                second += (first // 100) * 100 if first >= 100 else 2000
            return second if 1990 < second < 2100 else None
        year = first + 2000 if first < 100 else first
        return year if 1990 < year < 2100 else None
    except ValueError:
        return None


def _fits_filing(period_end: date, published: datetime) -> bool:
    """Results, their presentation and the call's transcript are filed within weeks of the quarter's end, never a year later."""
    return 3 <= (published.date() - period_end).days <= 150


def correct_periods() -> list[dict]:
    """Documents from the exchange that were filed automatically under a quarter their filing date rules out are filed again."""
    out = []
    for d in duck.rows("SELECT id, filename, doc_type, period_end, published_at FROM documents WHERE filed_by = 'auto' AND period_type = 'Q' "
                       "AND published_at IS NOT NULL AND doc_type IN ('concall_transcript', 'presentation', 'results')"):
        if _fits_filing(d["period_end"], d["published_at"]):
            continue
        head = "\n".join(r["text"] for r in duck.rows("SELECT text FROM document_pages WHERE doc_id = ? AND page <= 3 ORDER BY page", [d["id"]]))
        end, kind, why = guess_period(d["filename"] or "", head, d["doc_type"], d["published_at"])
        if end and end != d["period_end"]:
            row = duck.one("SELECT filing_evidence FROM documents WHERE id = ?", [d["id"]]) or {}
            evidence = {**json.loads(row.get("filing_evidence") or "{}"), "period": f"{why}; it was filed under {d['period_end']:%b %Y}, which its filing date rules out"}
            duck.cursor().execute("UPDATE documents SET period_end = ?, period_type = ?, filing_evidence = ? WHERE id = ?", [end, kind, json.dumps(evidence), d["id"]])
            out.append({"id": d["id"], "from": d["period_end"], "to": end})
    return out


def guess_period(filename: str, head: str, doc_type: str, published: datetime | None = None) -> tuple[date | None, str | None, str | None]:
    """(period end, 'Q' or 'A', evidence). Indian financial year: Q1 = Apr-Jun, FY27 ends 31 Mar 2027."""
    text = re.sub(r"[_]+", " ", filename) + "\n" + head[:8000]
    timely = published is not None and doc_type in ("concall_transcript", "presentation", "results")
    for q_m in re.finditer(r"\bQ\s?([1-4])\s*[,\-–]?\s*(?:of\s+)?F\.?Y\.?\s*'?\s?(\d{4}|\d{2})(?:\s*[-–/]\s*(\d{4}|\d{2}))?\b", text, flags=re.I):
        fy = _fy_end_year(q_m.group(2), q_m.group(3))
        if fy:
            q = int(q_m.group(1))
            month = [6, 9, 12, 3][q - 1]
            end = _month_end(fy if month == 3 else fy - 1, month)
            if timely and published is not None and not _fits_filing(end, published):
                continue                                      # "Q2 of FY 2025" in the letter of a call held in November 2025: read on
            return end, "Q", f"'{' '.join(q_m.group(0).split())}'"
    m = re.search(r"(quarter|half[\s-]year|nine[\s-]months?|year)(?:\s+and\s+(?:half[\s-]year|nine[\s-]months?|year))?\s+ended\s+(?:on\s+)?"
                  r"(?:(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9}),?\s+(\d{4})|([A-Za-z]{3,9})\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4}))",
                  text, flags=re.I)
    if m:
        month_name = (m.group(3) or m.group(5) or "").lower()
        year = int(m.group(4) or m.group(7))
        if month_name in MONTHS and MONTHS[month_name] in (3, 6, 9, 12):
            kind = "A" if m.group(1).lower() == "year" and "quarter" not in m.group(0).lower() else "Q"
            return _month_end(year, MONTHS[month_name]), kind, f"'{' '.join(m.group(0).split())}'"
    if doc_type == "annual_report":
        m = re.search(r"(?:annual\s+report|F\.?Y\.?)\D{0,24}?(\d{4})\s*[-–/]\s*(\d{4}|\d{2})\b", text, flags=re.I)
        if m:
            fy = _fy_end_year(m.group(1), m.group(2))
            if fy:
                return date(fy, 3, 31), "A", f"'{' '.join(m.group(0).split())}'"
        m = re.search(r"\bF\.?Y\.?\s*'?\s?(\d{4}|\d{2})\b", text, flags=re.I)
        if m and (fy := _fy_end_year(m.group(1), None)):
            return date(fy, 3, 31), "A", f"'{' '.join(m.group(0).split())}'"
    m = re.search(r"\bF\.?Y\.?\s*'?\s?(\d{4}|\d{2})(?:\s*[-–/]\s*(\d{4}|\d{2}))?\b", text, flags=re.I) if doc_type != "concall_transcript" else None
    if m and (fy := _fy_end_year(m.group(1), m.group(2))):
        return date(fy, 3, 31), "A", f"'{' '.join(m.group(0).split())}'"
    if published is not None and doc_type in ("concall_transcript", "presentation", "results"):
        d = published.date()
        month = ((d.month - 1) // 3) * 3          # the last completed calendar quarter
        end = _month_end(d.year if month else d.year - 1, month or 12)
        return end, "Q", f"the latest quarter before it was published on {d.strftime('%d %b %Y')} (a guess: please check)"
    return None, None, None


def _norm_name(name: str) -> str:
    n = re.sub(r"[^a-z0-9& ]+", " ", name.lower().replace("&amp;", "&"))
    n = re.sub(r"\b(limited|ltd|the)\b", " ", n)
    return re.sub(r"\s+", " ", n).strip()


_names_cache: dict = {"stamp": None, "names": {}, "symbols": {}}


def _security_index() -> tuple[dict[str, str], dict[str, str]]:
    stamp = duck.scalar("SELECT count(*) FROM securities")
    if _names_cache["stamp"] != stamp:
        names: dict[str, str] = {}
        symbols: dict[str, str] = {}
        rows = duck.rows("SELECT isin, name, nse_symbol, status, instrument FROM securities "
                         "WHERE instrument IN ('equity', 'sme') ORDER BY (status = 'active') DESC")
        for r in rows:
            if r["name"]:
                names.setdefault(_norm_name(r["name"]), r["isin"])
            if r["nse_symbol"]:
                symbols.setdefault(r["nse_symbol"].upper(), r["isin"])
        _names_cache.update(stamp=stamp, names=names, symbols=symbols)
    return _names_cache["names"], _names_cache["symbols"]


def guess_company(filename: str, head: str) -> tuple[str | None, str | None]:
    """(isin, evidence). An exact company name on the first pages wins; then an NSE symbol in the file name."""
    names, symbols = _security_index()
    found: dict[str, tuple[int, int, str]] = {}
    text = head[:6000]
    for m in re.finditer(r"([A-Z][A-Za-z0-9&.'\-]*(?:[ \n]+(?:[A-Z&][A-Za-z0-9&.'\-]*|and|of|\([A-Za-z ]+\))){0,7})[ \n]+(?:Limited|LIMITED|Ltd\.?|LTD\.?)", text):
        words = m.group(1).replace("\n", " ").split()
        for start in range(len(words)):                       # "Transcript of HDFC Bank" -> try shorter tails
            isin = names.get(_norm_name(" ".join(words[start:])))
            if isin:
                count, first, _ = found.get(isin, (0, m.start(), ""))
                found[isin] = (count + 1, min(first, m.start()), " ".join(words[start:]) + " Limited")
                break
    if found:
        isin, (count, _, shown) = max(found.items(), key=lambda kv: (kv[1][0], -kv[1][1]))
        return isin, f"'{shown}' on the first pages ({count} time{'s' if count != 1 else ''})"
    for token in re.findall(r"[A-Z][A-Z0-9&\-]{2,14}", re.sub(r"[_.]+", " ", filename)):
        if token in symbols and token not in ("PDF", "THE", "AND", "LTD", "NSE", "BSE", "TRANSCRIPT", "ANNUAL", "REPORT"):
            return symbols[token], f"NSE symbol {token} in the file name"
    return None, None


# ----------------------------------------------------------------------------- store

def _row(r: dict) -> dict:
    out = dict(r)
    out["doc_type_label"] = DOC_TYPES.get(out.get("doc_type") or "other", "Other")
    pe, pt = out.get("period_end"), out.get("period_type")
    out["period_label"] = fiscal_label(pt, pe) if pe and pt else None
    try:
        out["filing_evidence"] = json.loads(out["filing_evidence"]) if out.get("filing_evidence") else {}
    except (TypeError, ValueError):
        out["filing_evidence"] = {}
    out["searchable"] = out.get("status") == "ready"
    out["display_title"] = display_title(out)
    return out


_SELECT = ("SELECT d.*, s.name AS company, COALESCE(s.nse_symbol, s.bse_symbol, s.bse_code) AS symbol, "
           "(SELECT count(*) FROM document_summaries x WHERE x.doc_id = d.id AND x.kind = 'concall') AS summaries "
           "FROM documents d LEFT JOIN securities s ON s.isin = d.isin")


def get(doc_id: str) -> dict | None:
    r = duck.one(f"{_SELECT} WHERE d.id = ?", [doc_id])
    return _row(r) if r else None


def listing(isin: str | None = None, doc_type: str | None = None) -> dict:
    where, params = [], []
    if isin:
        where.append("d.isin = ?")
        params.append(isin)
    if doc_type:
        where.append("d.doc_type = ?")
        params.append(doc_type)
    sql = _SELECT + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY d.period_end DESC NULLS LAST, d.added_at DESC"
    docs = [_row(r) for r in duck.rows(sql, params)]
    companies = duck.rows("SELECT d.isin, s.name, COALESCE(s.nse_symbol, s.bse_symbol, s.bse_code) AS symbol, count(*) AS documents "
                          "FROM documents d LEFT JOIN securities s USING (isin) WHERE d.isin IS NOT NULL GROUP BY ALL ORDER BY s.name")
    totals = duck.one("SELECT count(*) AS documents, COALESCE(sum(pages), 0) AS pages, COALESCE(sum(bytes), 0) AS bytes, "
                      "count(*) FILTER (WHERE status <> 'ready') AS not_searchable FROM documents") or {}
    return {"documents": docs, "companies": companies, "totals": totals, "types": [{"key": k, "label": v} for k, v in DOC_TYPES.items()],
            "search_engine": search_engine()}


def add(data: bytes, filename: str, *, isin: str | None = None, doc_type: str | None = None, period_end: date | None = None,
        period_type: str | None = None, source: str = "upload", source_url: str | None = None,
        published_at: datetime | None = None, title: str | None = None) -> dict:
    """Store one PDF, read its text, file it and index it. Adding the same file twice changes nothing."""
    if len(data) > MAX_BYTES:
        raise DocumentError(f"This file is {len(data) / 1e6:.0f} MB; the library takes files up to {MAX_BYTES // (1024 * 1024)} MB.")
    if not data:
        raise DocumentError("This file is empty.")
    sha = hashlib.sha256(data).hexdigest()
    doc_id = sha[:16]
    existing = get(doc_id)
    if existing:
        return {**existing, "already": True}
    pages = read_pdf(data)
    safe = re.sub(r"[^A-Za-z0-9._\- ]+", "_", Path(filename or "document.pdf").name)[-120:] or "document.pdf"
    if not safe.lower().endswith(".pdf"):
        safe += ".pdf"
    stored = f"{doc_id}_{safe}"
    head = "\n".join(pages[:4])
    text_pages = sum(1 for p in pages if len(p) >= 40)
    chars = sum(len(p) for p in pages)
    evidence: dict[str, str] = {}
    user_filed = bool(isin and doc_type and period_end)
    if not doc_type:
        doc_type, why = guess_type(filename or "", head, len(pages))
        if why:
            evidence["type"] = why
    if doc_type not in DOC_TYPES:
        doc_type = "other"
    if not isin:
        isin, why = guess_company(filename or "", head)
        if why:
            evidence["company"] = why
    if not period_end:
        period_end, period_type, why = guess_period(filename or "", head, doc_type, published_at)
        if why:
            evidence["period"] = why
    status, note = "ready", None
    if not pages:
        status, note = "error", "This PDF has no pages."
    elif text_pages == 0 or chars < 200:
        status, note = "no_text", ("This PDF has no selectable text (it looks like a scan), so it cannot be searched or "
                                   "summarised. It is kept in the library.")
    elif text_pages < len(pages) * 0.5:
        note = f"Only {text_pages} of {len(pages)} pages have selectable text; the others look like scans and are not searchable."
    if len(pages) <= 3 and doc_type == "concall_transcript" and status == "ready":
        note = (note + " " if note else "") + ("This file is only a short letter: the transcript itself may be on the company's "
                                               "website or in another filing.")
    (library_dir() / stored).write_bytes(data)
    cur = duck.cursor()
    cur.execute("BEGIN")
    try:
        cur.execute(
            "INSERT INTO documents (id, sha256, filename, stored_name, bytes, isin, doc_type, period_end, period_type, title, pages, "
            "text_pages, chars, status, note, filed_by, filing_evidence, source, source_url, published_at, added_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [doc_id, sha, filename, stored, len(data), isin, doc_type, period_end, period_type if period_end else None,
             title or _title_from(filename, head), len(pages), text_pages, chars, status, note, "user" if user_filed else "auto",
             json.dumps(evidence), source, source_url, published_at, duck.now()])
        _store_text(cur, doc_id, pages, doc_type)
        cur.execute("COMMIT")
    except Exception:
        cur.execute("ROLLBACK")
        (library_dir() / stored).unlink(missing_ok=True)
        raise
    _mark_dirty()
    out = get(doc_id) or {}
    return {**out, "already": False}


_LETTERHEAD = re.compile(r"(?i)^(page \d|©|to,?$|date|ref|bse|national stock|the (manager|secretary)|regd|registered|corporate office|"
                         r"cin\b|tel|phone|fax|e-?mail|website|www\.|scrip|symbol|dear )|\b(floor|building|road|marg|nagar|mumbai|"
                         r"bengaluru|bangalore|delhi|chennai|hyderabad|pune|kolkata|gurugram|noida)\b|@|\d{6}")


def _title_from(filename: str | None, head: str) -> str:
    """A heading line from the first pages (not the letterhead or the address), else the file name."""
    for line in head.split("\n")[:40]:
        s = line.strip(" “”\"'")
        if 12 <= len(s) <= 110 and not _LETTERHEAD.search(s) and re.search(r"[A-Za-z]{4}", s):
            return s
    return Path(filename or "Document").stem.replace("_", " ")[:110]


def display_title(doc: dict) -> str:
    """'Reliance Industries: Concall transcript, Q2 FY27' when the filing is known; else the document's own heading."""
    kind = doc.get("doc_type")
    if doc.get("company") and kind and kind != "other":
        label = DOC_TYPES[kind] + (f", {doc['period_label']}" if doc.get("period_label") else "")
        return f"{doc['company']}: {label}"
    return doc.get("title") or doc.get("filename") or "Document"


def _store_text(cur, doc_id: str, pages: list[str], doc_type: str | None = None) -> None:
    drop = repeated_lines(pages)
    transcript = doc_type == "concall_transcript"
    management = management_names(pages) if transcript else set()
    analysts = analyst_names(pages) if transcript else set()
    speakers = speaker_labels(pages, management | analysts) if transcript else set()
    page_rows, chunk_rows = [], []
    spoken = label_speakers(pages) if transcript else pages
    if spoken is not pages:
        speakers = speaker_labels(spoken, management | analysts)
    for i, text in enumerate(pages, 1):
        page_rows.append((doc_id, i, text))
        for seq, c in enumerate(chunk_page(spoken[i - 1], drop, speakers)):
            role = role_of(c["speaker"], management, analysts or None) if transcript else None
            chunk_rows.append((f"{doc_id}:{i}:{seq}", doc_id, i, seq, c["text"], c["speaker"], role))
    if page_rows:
        cur.executemany("INSERT INTO document_pages VALUES (?, ?, ?)", page_rows)
    if chunk_rows:
        cur.executemany("INSERT INTO document_chunks VALUES (?, ?, ?, ?, ?, ?, ?)", chunk_rows)


def update(doc_id: str, changes: dict) -> dict:
    doc = get(doc_id)
    if doc is None:
        raise DocumentError("That document is not in the library.")
    sets, params = [], []
    if "isin" in changes:
        isin = changes["isin"] or None
        if isin and not duck.scalar("SELECT count(*) FROM securities WHERE isin = ?", [isin]):
            raise DocumentError("That company is not in the security master.")
        sets.append("isin = ?")
        params.append(isin)
    if "doc_type" in changes:
        if changes["doc_type"] not in DOC_TYPES:
            raise DocumentError("Unknown document type.")
        sets.append("doc_type = ?")
        params.append(changes["doc_type"])
    if "title" in changes:
        sets.append("title = ?")
        params.append((changes["title"] or "").strip()[:200] or doc["title"])
    if "period_end" in changes or "period_type" in changes:
        pe = changes.get("period_end", doc["period_end"])
        pt = changes.get("period_type", doc["period_type"])
        if isinstance(pe, str) and pe:
            try:
                pe = date.fromisoformat(pe)
            except ValueError as exc:
                raise DocumentError("The period must be a date such as 2026-09-30.") from exc
        if pe and pt not in ("Q", "A"):
            raise DocumentError("Say whether the period is a quarter or a year.")
        sets += ["period_end = ?", "period_type = ?"]
        params += [pe or None, pt if pe else None]
    if sets:
        sets.append("filed_by = 'user'")
        duck.cursor().execute(f"UPDATE documents SET {', '.join(sets)} WHERE id = ?", [*params, doc_id])
    return get(doc_id) or {}


def delete(doc_id: str) -> bool:
    doc = get(doc_id)
    if doc is None:
        return False
    cur = duck.cursor()
    for table, col in (("document_chunks", "doc_id"), ("document_pages", "doc_id"), ("document_summaries", "doc_id"), ("documents", "id")):
        cur.execute(f"DELETE FROM {table} WHERE {col} = ?", [doc_id])
    (library_dir() / doc["stored_name"]).unlink(missing_ok=True)
    _mark_dirty()
    return True


def page(doc_id: str, number: int) -> dict:
    doc = get(doc_id)
    if doc is None:
        raise DocumentError("That document is not in the library.")
    text = duck.scalar("SELECT text FROM document_pages WHERE doc_id = ? AND page = ?", [doc_id, number])
    if text is None:
        raise DocumentError("That page does not exist in this document.")
    chunks = duck.rows("SELECT chunk_id, seq, text, speaker, role FROM document_chunks WHERE doc_id = ? AND page = ? ORDER BY seq",
                       [doc_id, number])
    return {"document": doc, "page": number, "pages": doc["pages"], "text": text, "passages": chunks}


def file_path(doc_id: str) -> tuple[Path, dict]:
    doc = get(doc_id)
    if doc is None:
        raise DocumentError("That document is not in the library.")
    path = library_dir() / doc["stored_name"]
    if not path.exists():
        raise DocumentError("The stored file for this document is missing.")
    return path, doc


def full_text(doc_id: str) -> list[tuple[int, str]]:
    return [(r["page"], r["text"]) for r in duck.rows("SELECT page, text FROM document_pages WHERE doc_id = ? ORDER BY page", [doc_id])]


# ----------------------------------------------------------------------------- full-text search

def _fts_loaded() -> bool:
    """Load DuckDB's full-text-search extension (installing it once if this Mac does not have it yet)."""
    if _fts_state["loaded"] is not None and _fts_state.get("conn") is duck.connect():
        return bool(_fts_state["loaded"])
    cur = duck.cursor()
    ok = False
    try:
        cur.execute("LOAD fts")
        ok = True
    except Exception:
        try:
            cur.execute("INSTALL fts")
            cur.execute("LOAD fts")
            ok = True
        except Exception as exc:        # offline on first use: the plain scan below still works
            log.warning("DuckDB full-text search is not available (%s); using the plain scan", str(exc)[:120])
    _fts_state.update(loaded=ok, conn=duck.connect())
    return ok


def search_engine() -> dict:
    ok = _fts_loaded()
    return {"kind": "fts" if ok else "scan",
            "label": "DuckDB full-text search (BM25 ranking)" if ok else
            "Plain text scan (the full-text extension could not be loaded; results are still exact matches)"}


def _mark_dirty() -> None:
    duck.cursor().execute("INSERT OR REPLACE INTO document_meta VALUES ('fts_dirty', '1')")


def ensure_index() -> bool:
    """Rebuild the full-text index if documents changed since it was built. True when the index can be used."""
    if not _fts_loaded():
        return False
    with _index_lock:
        cur = duck.cursor()
        dirty = duck.scalar("SELECT value FROM document_meta WHERE key = 'fts_dirty'")
        exists = duck.scalar("SELECT count(*) FROM information_schema.schemata WHERE schema_name = 'fts_main_document_chunks'")
        if dirty == "1" or not exists:
            if not duck.scalar("SELECT count(*) FROM document_chunks"):
                if exists:
                    cur.execute("PRAGMA drop_fts_index('document_chunks')")
                cur.execute("INSERT OR REPLACE INTO document_meta VALUES ('fts_dirty', '0')")
                return False
            cur.execute("PRAGMA create_fts_index('document_chunks', 'chunk_id', 'text', stemmer = 'porter', stopwords = 'english', "
                        "strip_accents = 1, lower = 1, overwrite = 1)")
            cur.execute("INSERT OR REPLACE INTO document_meta VALUES ('fts_dirty', '0')")
        return True


STOPWORDS = set("a an and are as at be but by for from has have in is it its of on or that the this to was were what which who "
                "will with how did does do about into than then there their they them our we you your i".split())


def query_terms(q: str) -> tuple[list[str], list[str]]:
    """(words, quoted phrases) of a search box entry."""
    phrases = [p.strip().lower() for p in re.findall(r'"([^"]{2,80})"', q)]
    rest = re.sub(r'"[^"]*"', " ", q)
    words = [w for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9&.%\-]*", rest.lower()) if w not in STOPWORDS and len(w) > 1]
    for p in phrases:
        words += [w for w in re.findall(r"[a-z0-9]+", p) if w not in STOPWORDS]
    return list(dict.fromkeys(words)), phrases


def _stem(word: str) -> str:
    w = re.sub(r"[^a-z0-9]", "", word.lower())
    for suffix in ("ations", "ation", "ments", "ment", "ings", "ing", "ies", "ied", "ed", "es", "s", "ly"):
        if w.endswith(suffix) and len(w) - len(suffix) >= 4:
            return w[: -len(suffix)]
    return w


def snippet(text: str, words: list[str], phrases: list[str], width: int = 300) -> tuple[str, list[list[int]]]:
    """A window of the passage around its densest matches, with [start, end) ranges to highlight."""
    low = text.lower()
    stems = [s for s in {_stem(w) for w in words} if len(s) >= 2]
    spans: list[tuple[int, int]] = []
    for p in phrases:
        for m in re.finditer(re.escape(p), low):
            spans.append((m.start(), m.end()))
    for m in re.finditer(r"[a-z0-9][a-z0-9&.%\-]*", low):
        token = re.sub(r"[^a-z0-9]", "", m.group(0))
        if any(token.startswith(s) and (len(s) >= 3 or token == s) for s in stems):
            spans.append((m.start(), m.end()))
    spans.sort()
    if not spans or len(text) <= width:
        start = 0
    else:
        best, start = -1, 0
        for s, _ in spans:
            lo = max(0, s - width // 4)
            score = sum(1 for a, _ in spans if lo <= a < lo + width)
            if score > best:
                best, start = score, lo
        cut = text.rfind(" ", 0, start)
        start = cut + 1 if cut > 0 and start - cut < 30 else start
    end = min(len(text), start + width)
    if end < len(text):
        sp = text.rfind(" ", start, end)
        end = sp if sp > start + width // 2 else end
    piece = text[start:end]
    prefix = "… " if start > 0 else ""
    marks = [[a - start + len(prefix), min(b, end) - start + len(prefix)] for a, b in spans if a >= start and a < end]
    merged: list[list[int]] = []
    for a, b in marks:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return prefix + piece + (" …" if end < len(text) else ""), merged


def search(q: str, isin: str | None = None, doc_type: str | None = None, doc_id: str | None = None, limit: int = 40,
           doc_ids: list[str] | None = None, roles: list[str] | None = None) -> dict:
    """Ranked passages. Every hit names its document and page, so it can be opened and checked."""
    words, phrases = query_terms(q)
    if not words and not phrases:
        return {"query": q, "hits": [], "total": 0, "engine": search_engine(), "terms": []}
    limit = max(1, min(int(limit), 200))
    filters, params = ["d.status = 'ready'"], []
    if isin:
        filters.append("d.isin = ?")
        params.append(isin)
    if doc_type:
        filters.append("d.doc_type = ?")
        params.append(doc_type)
    if doc_id:
        filters.append("d.id = ?")
        params.append(doc_id)
    if doc_ids:
        filters.append(f"d.id IN ({', '.join('?' for _ in doc_ids)})")
        params += doc_ids
    if roles:
        filters.append(f"c.role IN ({', '.join('?' for _ in roles)})")
        params += roles
    for p in phrases:
        filters.append("lower(c.text) LIKE ?")
        params.append(f"%{p}%")
    where = " AND ".join(filters)
    cols = ("c.chunk_id, c.doc_id, c.page, c.seq, c.text, c.speaker, c.role, d.title, d.doc_type, d.period_end, d.period_type, d.isin, "
            "s.name AS company, COALESCE(s.nse_symbol, s.bse_symbol, s.bse_code) AS symbol")
    joins = "FROM document_chunks c JOIN documents d ON d.id = c.doc_id LEFT JOIN securities s ON s.isin = d.isin"
    rows: list[dict] = []
    used_fts = False
    if words and ensure_index():
        try:
            rows = duck.rows(
                f"SELECT * FROM (SELECT {cols}, fts_main_document_chunks.match_bm25(c.chunk_id, ?) AS score {joins} WHERE {where}) "
                f"WHERE score IS NOT NULL ORDER BY score DESC, doc_id, page, seq LIMIT ?", [" ".join(words), *params, limit])
            used_fts = True
        except Exception as exc:
            log.warning("full-text query failed (%s); falling back to the plain scan", str(exc)[:160])
    if not used_fts:
        stems = [s for s in {_stem(w) for w in words} if len(s) >= 2]
        like = " OR ".join("lower(c.text) LIKE ?" for _ in stems) or "TRUE"
        cand = duck.rows(f"SELECT {cols} {joins} WHERE {where} AND ({like}) LIMIT 5000", [*params, *[f"%{s}%" for s in stems]])
        for r in cand:
            low = r["text"].lower()
            hits = [low.count(s) for s in stems]
            r["score"] = sum(min(h, 5) for h in hits) + 3.0 * sum(1 for h in hits if h) if stems else 1.0
        rows = sorted(cand, key=lambda r: (-r["score"], r["doc_id"], r["page"], r["seq"]))[:limit]
    hits = []
    for r in rows:
        snip, marks = snippet(r["text"], words, phrases)
        hits.append({
            "chunk_id": r["chunk_id"], "doc_id": r["doc_id"], "page": r["page"], "score": round(float(r["score"]), 4),
            "snippet": snip, "highlights": marks, "speaker": r["speaker"], "role": r["role"], "title": r["title"],
            "doc_type": r["doc_type"], "doc_type_label": DOC_TYPES.get(r["doc_type"] or "other", "Other"),
            "period_label": fiscal_label(r["period_type"], r["period_end"]) if r["period_end"] and r["period_type"] else None,
            "isin": r["isin"], "company": r["company"], "symbol": r["symbol"], "text": r["text"],
        })
        hits[-1]["display_title"] = display_title({**hits[-1], "doc_type": r["doc_type"]})
    return {"query": q, "hits": hits, "total": len(hits), "engine": search_engine() if used_fts or not words else
            {"kind": "scan", "label": "Plain text scan"}, "terms": words, "phrases": phrases}
