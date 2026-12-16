"""Concall summaries: an operating-metrics table, management's guidance next to what was actually
reported, the main points and the risks raised: each item with its page and the words it rests on.

The model reads the transcript a few pages at a time and proposes items. Every item must point at a
page and quote the transcript; code then checks that the quote is really on that page and that every
figure in the item is on that page too. An item that fails either check is dropped and counted.
The "reported" side never comes from the model: it is read from the filed results in the database.
The tone score is a plain word count (calc/tone.py), kept apart from everything numeric.
"""
from __future__ import annotations

import difflib
import json
from datetime import date

from ..calc import tone as tone_calc
from ..calc.periods import fiscal_label
from ..db import duck
from ..providers import llm
from . import company, documents, grounding
from .document_sources import previous_quarter_end

MAX_REPLY_TOKENS = 2200        # with a full part (about 4,000 tokens) and the instructions, within the 8,192-token context
WINDOW_CHARS = 14000            # about 3,500 tokens: with the instructions and the reply it fits the 8,192-token context
TOPICS = ["revenue", "margin", "profit", "capex", "debt", "volume", "expansion", "other"]
CAPS = {"metrics": 70, "guidance": 30, "highlights": 24, "risks": 20}     # room for the Q&A at the end of a long call

ITEM = {"page": {"type": "integer"}, "quote": {"type": "string"}}
SCHEMA = {
    "type": "object",
    "properties": {
        "metrics": {"type": "array", "items": {"type": "object", "properties": {
            "metric": {"type": "string"}, "value": {"type": "string"}, "period": {"type": "string"}, **ITEM},
            "required": ["metric", "value", "period", "page", "quote"]}},
        "guidance": {"type": "array", "items": {"type": "object", "properties": {
            "topic": {"type": "string", "enum": TOPICS}, "statement": {"type": "string"}, **ITEM},
            "required": ["topic", "statement", "page", "quote"]}},
        "highlights": {"type": "array", "items": {"type": "object", "properties": {"text": {"type": "string"}, **ITEM},
                                                  "required": ["text", "page", "quote"]}},
        "risks": {"type": "array", "items": {"type": "object", "properties": {"text": {"type": "string"}, **ITEM},
                                             "required": ["text", "page", "quote"]}},
    },
    "required": ["metrics", "guidance", "highlights", "risks"],
}

SYSTEM = """You extract facts from part of an Indian company's earnings-call transcript for an investor. Work ONLY from the text given. Each page starts with a marker like [page 7].

Return four lists (any may be empty):
- metrics: operating and financial figures management states (revenue, EBITDA, margin, volumes, subscribers, stores, order book, capacity use, NPAs, deposits...). `metric` names it, with the business or segment when the call is about one ("Jio ARPU", "Retail revenue", "O2C EBITDA"); `value` is the figure copied EXACTLY as written with its unit (it must contain a number); `period` is the period it refers to as the text says it ("Q2 FY27", "this quarter", "H1").
- guidance: what management says about the FUTURE (targets, expectations, plans, outlook). `topic` is one of: revenue, margin, profit, capex, debt, volume, expansion, other. `statement` is one plain sentence. Past results are not guidance.
- highlights: the most important things said that are not a single number (strategy, demand, pricing, launches). At most 3.
- risks: concerns, headwinds or problems raised by management or analysts. At most 3.

Hard rules:
- Every item has `page` (from the marker above the text it comes from) and `quote`: 6 to 20 consecutive words copied exactly from that page that contain the fact.
- Never write a figure that is not in the text. Never calculate. Never guess a period.
- Skip greetings, disclaimers and the moderator. If a part has nothing worth keeping, return empty lists.
- At most 6 metrics and 4 guidance items for this part: keep the most important."""


def _windows(pages: list[tuple[int, str]]) -> list[list[tuple[int, str]]]:
    out: list[list[tuple[int, str]]] = []
    cur: list[tuple[int, str]] = []
    size = 0
    for number, text in pages:
        if len(text.strip()) < 40:
            continue
        if cur and size + len(text) > WINDOW_CHARS:
            out.append(cur)
            cur, size = [], 0
        cur.append((number, text))
        size += len(text)
    if cur:
        out.append(cur)
    return out


def _verify(item: dict, fields: list[str], window: dict[int, str]) -> tuple[dict | None, str | None]:
    """Keep an item only if its quote is on a page of this part and all its figures are on that page."""
    quote = str(item.get("quote") or "").strip()
    raw_page = item.get("page")
    try:
        page = int(raw_page) if raw_page is not None else -1
    except (TypeError, ValueError):
        page = -1
    candidates = [page] if page in window else []
    candidates += [p for p in window if p not in candidates]
    where = next((p for p in candidates if grounding.quote_found(quote, window[p])), None)
    if where is None:
        return None, "its quotation is not in the transcript"
    text = " ".join(str(item.get(f) or "") for f in fields)
    missing = grounding.numbers_supported(text, window[where])
    if missing:
        return None, f"a figure ({', '.join(missing[:3])}) is not on the page it cites"
    clean = {f: " ".join(str(item.get(f) or "").split()) for f in fields}
    if not all(clean[f] for f in fields if f != "period"):
        return None, "it was incomplete"
    if "value" in fields and not grounding.checkable(clean["value"]) and not any(ch.isdigit() for ch in clean["value"]):
        return None, "its value has no figure"
    return {**clean, "page": where, "quote": " ".join(quote.split())[:400]}, None


def _dedupe(items: list[dict], key_fields: list[str], cap: int) -> list[dict]:
    kept: list[dict] = []
    for it in items:
        sig = " ".join(it[f].lower() for f in key_fields)
        if any(difflib.SequenceMatcher(None, sig, " ".join(k[f].lower() for f in key_fields)).ratio() > 0.86 for k in kept):
            continue
        kept.append(it)
    return kept[:cap]


def reported(isin: str | None, period_end: date | None) -> dict | None:
    """The filed results for the call's quarter, the quarter before and the same quarter a year earlier:
    read from the database, never from the model."""
    if not isin or not period_end:
        return None
    fin = company.financials(isin, None, "quarterly")
    if not fin.get("available"):
        return None
    idx = {p["period_end"]: i for i, p in enumerate(fin["periods"])}
    prev = previous_quarter_end(period_end)
    year_ago = date(period_end.year - 1, period_end.month, period_end.day)
    cols = [(label, d) for label, d in (("This quarter", period_end), ("Previous quarter", prev), ("Same quarter last year", year_ago))
            if d.isoformat() in idx]
    if not cols or period_end.isoformat() not in idx:
        return None
    wanted = [("revenue", "Sales"), ("interest_earned", "Interest earned"), ("nii", "Net interest income"), ("operating_profit", "Operating profit"),
              ("opm", "OPM %"), ("pat", "Net profit"), ("eps", "EPS (Rs)")]
    rows = []
    for st in fin["statements"]:
        by_key = {r.get("key"): r for r in st["rows"]}
        for key, label in wanted:
            r = by_key.get(key)
            if not r:
                continue
            vals = [r["values"][idx[d.isoformat()]] for _, d in cols]
            if all(v is None for v in vals):
                continue
            yoy = r["yoy"][idx[period_end.isoformat()]] if r.get("yoy") else None
            rows.append({"key": key, "label": label, "unit": r["unit"], "values": vals, "yoy_pct": yoy})
    if not rows:
        return None
    period = fin["periods"][idx[period_end.isoformat()]]
    return {"columns": [{"label": label, "period": fiscal_label("Q", d), "period_end": d.isoformat()} for label, d in cols],
            "rows": rows, "basis": fin["basis"], "unit": fin["unit"], "source": fin["source"], "status": fin["status"],
            "filed_at": period.get("filed_at"), "link": {"path": f"/company/{isin}", "tab": "financials"}}


TOPIC_ACTUALS = {"revenue": ["revenue", "interest_earned", "nii"], "margin": ["opm"], "profit": ["pat", "operating_profit", "eps"]}


def previous_guidance(isin: str | None, period_end: date | None) -> dict | None:
    """Guidance from the previous quarter's call, if that transcript is in the library and summarised."""
    if not isin or not period_end:
        return None
    prev = previous_quarter_end(period_end)
    row = duck.one(
        "SELECT d.id, s.payload FROM documents d JOIN document_summaries s ON s.doc_id = d.id AND s.kind = 'concall' "
        "WHERE d.isin = ? AND d.doc_type = 'concall_transcript' AND d.period_end = ? ORDER BY s.created_at DESC LIMIT 1", [isin, prev])
    if not row:
        has_doc = duck.scalar("SELECT id FROM documents WHERE isin = ? AND doc_type = 'concall_transcript' AND period_end = ? LIMIT 1", [isin, prev])
        return {"available": False, "period": fiscal_label("Q", prev), "doc_id": has_doc,
                "reason": ("The previous quarter's transcript is in the library but has not been summarised yet." if has_doc else
                           "The previous quarter's transcript is not in the library, so last quarter's guidance cannot be set against this quarter's results.")}
    payload = json.loads(row["payload"])
    return {"available": True, "period": fiscal_label("Q", prev), "doc_id": row["id"], "items": payload.get("guidance", [])}


def tone(doc_id: str) -> dict:
    """Tone of the transcript: management's words when the speakers could be told apart, else all of it."""
    rows = duck.rows("SELECT text, role FROM document_chunks WHERE doc_id = ? ORDER BY page, seq", [doc_id])
    mgmt = " ".join(r["text"] for r in rows if r["role"] == "management")
    analysts = " ".join(r["text"] for r in rows if r["role"] == "analyst")
    everything = " ".join(r["text"] for r in rows if r["role"] != "moderator")
    use_mgmt = len(tone_calc.words(mgmt)) >= 400
    main = tone_calc.tone_score(mgmt if use_mgmt else everything)
    out = {"scope": "management remarks and answers" if use_mgmt else "the whole transcript (speakers could not be told apart)",
           **main, "label": tone_calc.describe(main["score"]), "formula_id": "concall_tone",
           "method": "(positive words − negative words) / (positive + negative words); a negated positive word counts as negative. "
                     "A word count, not a judgement of the results."}
    if use_mgmt and len(tone_calc.words(analysts)) >= 200:
        a = tone_calc.tone_score(analysts)
        out["analysts"] = {"score": a["score"], "positive": a["positive"], "negative": a["negative"], "words": a["words"]}
    return out


def get(doc_id: str) -> dict | None:
    row = duck.one("SELECT created_at, engine, model, payload FROM document_summaries WHERE doc_id = ? AND kind = 'concall'", [doc_id])
    if not row:
        return None
    return {**json.loads(row["payload"]), "created_at": row["created_at"], "engine": {"name": row["engine"], "model": row["model"]}}


def view(doc_id: str) -> dict:
    """What the summary page shows: the stored AI extraction plus the parts that never need the AI."""
    doc = documents.get(doc_id)
    if doc is None:
        raise documents.DocumentError("That document is not in the library.")
    summary = get(doc_id)
    rep = reported(doc.get("isin"), doc.get("period_end")) if doc.get("period_type") == "Q" else None
    out = {"document": doc, "summary": summary, "tone": tone(doc_id) if doc["status"] == "ready" else None,
           "reported": rep,
           "previous_guidance": previous_guidance(doc.get("isin"), doc.get("period_end")) if doc.get("period_type") == "Q" else None,
           "can_summarise": doc["status"] == "ready" and doc["doc_type"] in ("concall_transcript", "presentation")}
    if summary and rep:
        keys = {r["key"] for r in rep["rows"]}
        for g in summary.get("guidance", []):
            g["actual_keys"] = [k for k in TOPIC_ACTUALS.get(g.get("topic"), []) if k in keys]
    if not out["can_summarise"]:
        out["why_not"] = ("This document has no readable text." if doc["status"] != "ready" else
                          "Summaries are written for concall transcripts and investor presentations. Change this document's type if it is one.")
    return out


def summarise(doc_id: str, progress=None) -> dict:
    say = progress or (lambda *_: None)
    doc = documents.get(doc_id)
    if doc is None:
        raise documents.DocumentError("That document is not in the library.")
    if doc["status"] != "ready":
        raise documents.DocumentError("This document has no readable text, so it cannot be summarised.")
    pages = documents.full_text(doc_id)
    windows = _windows(pages)
    if not windows:
        raise documents.DocumentError("This document has no readable text, so it cannot be summarised.")
    eng = llm.engine()
    found: dict[str, list[dict]] = {"metrics": [], "guidance": [], "highlights": [], "risks": []}
    dropped: list[dict] = []
    unread: list[str] = []
    fields = {"metrics": ["metric", "value", "period"], "guidance": ["topic", "statement"], "highlights": ["text"], "risks": ["text"]}
    seconds = 0.0
    model = ""
    name = doc.get("company") or "the company"
    queue = list(windows)
    done_parts = 0
    while queue:
        win = queue.pop(0)
        done_parts += 1
        say(f"Reading pages {win[0][0]} to {win[-1][0]} (part {done_parts} of {done_parts + len(queue)})…", None)
        body = "\n\n".join(f"[page {n}]\n{t}" for n, t in win)
        reply = eng.chat(SYSTEM, f"Company: {name}. Call: {doc.get('period_label') or 'period not known'}.\n\n{body}", schema=SCHEMA,
                         max_tokens=MAX_REPLY_TOKENS)
        seconds += reply.seconds
        model = reply.model
        data = llm.parse_json(reply.text)
        if data is None and len(win) > 1:
            # A reply cut short (too much to say about these pages) or not JSON: read the two halves separately.
            half = len(win) // 2
            queue[:0] = [win[:half], win[half:]]
            continue
        if data is None:                           # one page that still cannot be read: say so, never drop it silently
            unread.append(str(win[0][0]))
            data = {}
        lookup = dict(win)
        for kind, flds in fields.items():
            for raw in (data.get(kind) or []):
                if not isinstance(raw, dict):
                    continue
                if kind == "guidance" and raw.get("topic") not in TOPICS:
                    raw["topic"] = "other"
                item, why = _verify(raw, flds, lookup)
                if item is None:
                    dropped.append({"kind": kind, "reason": why, "text": str(raw.get("statement") or raw.get("text") or raw.get("metric") or "")[:160]})
                else:
                    found[kind].append(item)
    result = {
        "metrics": _dedupe(found["metrics"], ["metric", "value"], CAPS["metrics"]),
        "guidance": _dedupe(found["guidance"], ["statement"], CAPS["guidance"]),
        "highlights": _dedupe(found["highlights"], ["text"], CAPS["highlights"]),
        "risks": _dedupe(found["risks"], ["text"], CAPS["risks"]),
        "dropped": dropped[:60], "dropped_count": len(dropped), "parts": done_parts, "pages": doc["pages"], "seconds": round(seconds, 1),
        "unread_pages": unread,
        "checks": "Each item's quotation was found on the page it cites, and every figure in the item is on that page. "
                  "Items that failed either check were left out.",
    }
    duck.cursor().execute("INSERT OR REPLACE INTO document_summaries VALUES (?, 'concall', ?, ?, ?, ?)",
                          [doc_id, duck.now(), getattr(eng, "name", "ollama"), model, json.dumps(result)])
    return view(doc_id)


def tone_for_event(isin: str, period_end: date) -> dict | None:
    """The tone score of the transcript for one quarter, for PEAD research (kept separate from the PEAD Score)."""
    doc_id = duck.scalar("SELECT id FROM documents WHERE isin = ? AND doc_type = 'concall_transcript' AND period_end = ? "
                         "AND status = 'ready' ORDER BY added_at DESC LIMIT 1", [isin, period_end])
    if not doc_id:
        return None
    return {"doc_id": doc_id, **tone(doc_id)}
