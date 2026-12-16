"""The research assistant: answers from the app's own data and my documents, with a source for every claim.

How an answer is made:
  1. work out what is being asked (a screen, a company question, a document question);
  2. gather numbered sources: passages from my documents (full-text search) and tables of the
     company's reported figures, exactly as the app shows them;
  3. the model writes short statements, each naming the sources it rests on, and lists what the
     sources do not contain;
  4. `grounding.check_all` checks every figure against the cited sources in plain code. A statement
     with a figure that is in no source is withheld; one with no source is set apart; nothing is
     "fixed up".

The model never sees anything but the sources, is told to copy figures and never compute, and is not
the last word: step 4 is. Screens are different: the model only writes the query (see nl_screen).
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid

from ..db import duck, sqlite
from ..providers import llm
from . import assistant_data, documents, grounding, nl_screen, search

DISCLAIMER = "For education and research only. Not investment advice."
SOURCE_CHAR_BUDGET = 15000
MAX_DOC_PASSAGES = 7

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "statements": {"type": "array", "items": {
            "type": "object",
            "properties": {"text": {"type": "string"}, "sources": {"type": "array", "items": {"type": "string"}},
                           "type": {"type": "string", "enum": ["fact", "interpretation"]}},
            "required": ["text", "sources", "type"]}},
        "not_found": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["statements", "not_found"],
}

SWOT_SCHEMA = {
    "type": "object",
    "properties": {
        "statements": {"type": "array", "items": {
            "type": "object",
            "properties": {"section": {"type": "string", "enum": ["strength", "weakness", "opportunity", "threat"]},
                           "text": {"type": "string"}, "sources": {"type": "array", "items": {"type": "string"}},
                           "type": {"type": "string", "enum": ["fact", "interpretation"]}},
            "required": ["section", "text", "sources", "type"]}},
        "not_found": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["statements", "not_found"],
}

RULES = """You are the research assistant inside Market Lens, an Indian equity research app. You work ONLY from the numbered sources in the user's message. You have no other knowledge of any company.

Rules, in order of importance:
1. Never write a number, price, date, estimate or announcement that is not in a source. Copy each figure exactly as the source writes it, with its unit and period. Do not calculate, add, subtract, average, convert units or round differently. If a comparison needs a number the sources do not give, say what is missing instead.
2. Every statement lists the ids of the sources it comes from (for example ["S2"]). A statement you cannot tie to a source must not be written.
3. If the sources do not contain what was asked, put a short note in `not_found` saying what is missing. An honest "not in the sources" is a good answer.
4. `type` is "fact" for what a source states, and "interpretation" for your own reading of those facts. An interpretation cites the facts it rests on and contains no new figure.
5. No investment advice: no buy/sell/hold, no price targets, no predictions.
6. Plain short sentences. One point per statement. At most {limit} statements. Financial years: FY26 means the year ended March 2026; Q1 is April to June."""

SWOT_RULES = RULES + """

Task: draft a SWOT for the company from the sources. `section` is strength, weakness, opportunity or threat. Strengths and weaknesses are facts about the company today. Opportunities and threats must rest on something a source says (management commentary, a risk the report names, a trend in the figures); if the sources say nothing forward-looking, write none and say so in `not_found`. Two to four statements per section at most."""

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


# ----------------------------------------------------------------------------- understanding the question

SCREEN_HINT = re.compile(r"^\s*(?:show|find|list|screen|which|what|give me|get)?\s*(?:me\s+)?(?:all\s+|the\s+)?(?:companies|stocks|shares|firms|businesses|"
                         r"small[\s-]?caps?|mid[\s-]?caps?|large[\s-]?caps?|banks|nbfcs)\b.*\b(?:with|having|where|that have|that are|whose|above|below|over|under)\b", re.I)
_NAME_NOISE = {"limited", "ltd", "india", "indian", "company", "industries", "the", "and", "of", "bank", "finance", "financial", "services",
               "corporation", "enterprises", "international", "global", "group", "holdings", "technologies", "infrastructure", "power", "energy"}


def find_companies(question: str, limit: int = 4) -> list[dict]:
    """Companies named in a question: an exact NSE symbol, or the start of a company's name.
    Conservative on purpose: a wrong match would put the wrong company's figures in front of the model."""
    found: dict[str, dict] = {}
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9&\-]*", question)
    symbols = {r["nse_symbol"]: r for r in duck.rows(
        "SELECT isin, nse_symbol, name FROM securities WHERE nse_symbol IS NOT NULL AND instrument IN ('equity', 'sme')")}
    for t in tokens:
        if t.isupper() and len(t) >= 3 and t in symbols:
            found.setdefault(symbols[t]["isin"], {"isin": symbols[t]["isin"], "symbol": t, "name": symbols[t]["name"], "matched": t})
    words = question.split()
    for size in (3, 2, 1):
        for i in range(len(words) - size + 1):
            chunk = words[i:i + size]
            if not all(w[:1].isupper() for w in chunk):
                continue
            phrase = " ".join(re.sub(r"[^A-Za-z0-9&\-]", "", w) for w in chunk).strip()
            if len(phrase) < 3 or phrase.lower() in _NAME_NOISE or (size == 1 and (i == 0 or len(phrase) < 4)):
                continue
            hits = search.securities(phrase, limit=3)
            if not hits:
                continue
            top = hits[0]
            name = (top["name"] or "").lower()
            sym = (top["symbol"] or "").lower()
            exactish = sym == phrase.lower() or name.startswith(phrase.lower() + " ") or name == phrase.lower()
            if exactish and top["status"] == "active" and top["instrument"] in ("equity", "sme"):
                found.setdefault(top["isin"], {"isin": top["isin"], "symbol": top["symbol"], "name": top["name"], "matched": phrase})
    return list(found.values())[:limit]


def classify(question: str, isin: str | None, doc_id: str | None, mode: str) -> str:
    if mode in ("screen", "company", "documents"):
        return mode
    if doc_id:
        return "documents"
    if not isin and SCREEN_HINT.search(question):
        return "screen"
    return "company" if isin else "auto"


# ----------------------------------------------------------------------------- sources

def _doc_sources(question: str, isins: list[str], doc_id: str | None, limit: int, exclude_words: set[str]) -> list[dict]:
    words, _ = documents.query_terms(question)
    q = " ".join(w for w in words if w not in exclude_words) or question
    hits: list[dict] = []
    if doc_id:
        hits = documents.search(q, doc_id=doc_id, limit=limit)["hits"]
    elif isins:
        per = max(2, limit // len(isins))
        for isin in isins:
            hits += documents.search(q, isin=isin, limit=per)["hits"]
    else:
        hits = documents.search(q, limit=limit)["hits"]
    out = []
    for h in hits[:limit]:
        who = f" ({h['speaker']}{', ' + h['role'] if h.get('role') else ''})" if h.get("speaker") else ""
        out.append({"kind": "document", "label": f"{h['display_title']}, page {h['page']}{who}", "text": h["text"],
                    "doc_id": h["doc_id"], "page": h["page"], "isin": h.get("isin"), "snippet": h["snippet"],
                    "highlights": h["highlights"], "score": h["score"]})
    return out


def _number(sources: list[dict], budget: int = SOURCE_CHAR_BUDGET) -> list[dict]:
    """Give sources their ids (S1, S2...) and keep within the model's context: data tables first, then passages."""
    kept: list[dict] = []
    used = 0
    for s in sources:
        size = len(s["text"]) + len(s["label"]) + 12
        if used + size > budget and kept:
            continue
        used += size
        kept.append({**s, "id": f"S{len(kept) + 1}"})
    return kept


def _prompt(sources: list[dict], question: str) -> str:
    blocks = [f"[{s['id']}] {s['label']}\n{s['text']}" for s in sources]
    return "Sources:\n\n" + "\n\n".join(blocks) + f"\n\nQuestion: {question}"


def _public_source(s: dict) -> dict:
    return {k: s.get(k) for k in ("id", "kind", "label", "text", "doc_id", "page", "isin", "link", "snippet", "highlights")}


# ----------------------------------------------------------------------------- answering

def _checked_payload(checked: list[grounding.Checked]) -> dict:
    def row(c: grounding.Checked) -> dict:
        return {"text": c.text, "sources": c.sources, "kind": c.kind, "status": c.status, "reason": c.reason,
                "added_sources": c.added_sources, **({"section": c.extra["section"]} if c.extra.get("section") else {})}

    shown = [row(c) for c in checked if c.status in ("ok", "weak")]
    unsourced = [row(c) for c in checked if c.status == "unsourced"]
    withheld = [{"reason": c.reason, "missing": c.missing} for c in checked if c.status == "withheld"]
    return {"statements": shown, "unsourced": unsourced, "withheld": withheld}


def _generate(sources: list[dict], question: str, system: str, schema: dict, max_tokens: int = 900) -> dict:
    reply = llm.engine().chat(system, _prompt(sources, question), schema=schema, max_tokens=max_tokens)
    data = llm.parse_json(reply.text)
    notes = []
    if data is None:
        return {"statements": [], "unsourced": [], "withheld": [], "not_found": [],
                "notes": ["The model's reply could not be read, so nothing is shown. Try asking again."],
                "engine": {"name": reply.engine, "model": reply.model, "seconds": reply.seconds, "location": getattr(llm.engine(), "location", "")}}
    raw = [s for s in (data.get("statements") or []) if isinstance(s, dict)]
    checked = grounding.check_all(raw, {s["id"]: f"{s['label']}\n{s['text']}" for s in sources}, allow=question)
    out = _checked_payload(checked)
    if reply.truncated:
        notes.append("The answer was cut short by the model's length limit.")
    out["not_found"] = [str(x).strip() for x in (data.get("not_found") or []) if str(x).strip()][:6]
    out["notes"] = notes
    out["engine"] = {"name": reply.engine, "model": reply.model, "seconds": reply.seconds,
                     "location": getattr(llm.engine(), "location", "")}
    return out


def answer(question: str, isin: str | None = None, doc_id: str | None = None, mode: str = "auto", progress=None) -> dict:
    """One full answer. `progress(text, partial)` is called as the work moves on."""
    question = " ".join(question.split())[:800]
    say = progress or (lambda *_: None)
    base = {"question": question, "disclaimer": DISCLAIMER}
    if len(question) < 3:
        return {**base, "kind": "error", "error": "Ask a question, for example: What did management say about margins?"}
    named = [] if isin else find_companies(question)
    intent = classify(question, isin, doc_id, mode)
    if intent == "screen":
        say("Writing a screener query…", None)
        tr = nl_screen.translate(question)
        # The query is shown, never run here: I open it in the Screener and press Run myself.
        return {**base, "kind": "screen", "screen": tr, "engine": tr.get("engine")}
    isins = [isin] if isin else [c["isin"] for c in named]
    doc = documents.get(doc_id) if doc_id else None
    if doc and doc.get("isin") and not isins:
        isins = [doc["isin"]]
    say("Finding the relevant figures and passages…", None)
    sources: list[dict] = []
    wants_docs = intent in ("documents", "auto") or bool(re.search(
        r"management|commentary|concall|call|said|say|guidance|outlook|transcript|annual report|presentation|strategy|risk|plan", question, re.I))
    if intent != "documents" or (isins and not doc_id and re.search(r"sales|profit|margin|roce|roe|debt|growth|eps|cash", question, re.I)):
        for i in isins[:3]:
            sources += assistant_data.for_company(i, question)[: (4 if len(isins) == 1 else 2)]
    name_words = {w.lower() for c in named for w in re.findall(r"[A-Za-z]+", f"{c['name']} {c['symbol']}")}
    if wants_docs or not sources:
        sources += _doc_sources(question, isins, doc_id, MAX_DOC_PASSAGES if sources else MAX_DOC_PASSAGES + 2, name_words)
    sources = _number(sources)
    result = {**base, "kind": "answer", "intent": intent, "companies": named if not isin else [], "isin": isin, "doc_id": doc_id,
              "sources": [_public_source(s) for s in sources]}
    if not sources:
        why = ("No document in your library matches this question, and no company was named."
               if not isins else "Nothing is loaded for this company yet: no statements and no documents.")
        return {**result, "statements": [], "unsourced": [], "withheld": [], "notes": [],
                "not_found": [why + " Add documents in the Library tab, or name a company (for example: RELIANCE)."]}
    say("Reading the sources and writing…", result)
    out = _generate(sources, question, RULES.replace("{limit}", "8"), ANSWER_SCHEMA)
    return {**result, **out}


def swot(isin: str, progress=None) -> dict:
    say = progress or (lambda *_: None)
    say("Gathering the figures, flags and what the documents say…", None)
    sources = assistant_data.for_company(isin, "", everything=True)
    for q, n in (("risk risks concerns challenges competition regulation headwinds", 3), ("growth opportunity outlook expansion demand new capacity", 3)):
        sources += _doc_sources(q, [isin], None, n, set())
    seen, unique = set(), []
    for s in sources:
        key = (s.get("doc_id"), s.get("page"), s["label"])
        if key not in seen:
            seen.add(key)
            unique.append(s)
    sources = _number(unique)
    name = duck.scalar("SELECT name FROM securities WHERE isin = ?", [isin]) or isin
    base = {"kind": "swot", "isin": isin, "question": f"SWOT draft for {name}", "disclaimer": DISCLAIMER,
            "sources": [_public_source(s) for s in sources],
            "draft_note": "A draft to edit, not a conclusion. Every line is tied to a source; lines the checks could not tie are left out."}
    if not sources:
        return {**base, "statements": [], "unsourced": [], "withheld": [], "notes": [],
                "not_found": ["Nothing is loaded for this company yet: load its filings (Refresh on its page) or add its documents."]}
    say("Drafting…", base)
    out = _generate(sources, f"Draft a SWOT for {name}.", SWOT_RULES.replace("{limit}", "14"), SWOT_SCHEMA, max_tokens=1200)
    if not any(s.get("doc_id") for s in sources):
        out["notes"].append("No documents for this company are in your library, so opportunities and threats rest only on the "
                            "reported figures and rule-based flags. Add its annual report or concall transcripts for a fuller draft.")
    return {**base, **out}


# ----------------------------------------------------------------------------- jobs (the model takes a while)

def _prune() -> None:
    cutoff = time.time() - 3600
    for key in [k for k, j in _jobs.items() if j["updated"] < cutoff]:
        _jobs.pop(key, None)


def start(kind: str, fn, **meta) -> dict:
    """Run `fn(progress)` in the background; the UI polls `job(id)`."""
    job_id = uuid.uuid4().hex[:12]
    job = {"id": job_id, "kind": kind, "status": "running", "progress": "Starting…", "partial": None, "result": None, "error": None,
           "started": time.time(), "updated": time.time(), **meta}
    with _jobs_lock:
        _prune()
        _jobs[job_id] = job

    def progress(text: str, partial: dict | None = None) -> None:
        job["progress"] = text
        if partial is not None:
            job["partial"] = partial
        job["updated"] = time.time()

    def run() -> None:
        try:
            job["result"] = fn(progress)
            job["status"] = "done"
        except llm.LLMUnavailable as exc:
            job["status"], job["error"] = "unavailable", str(exc)
        except Exception as exc:                       # the UI shows it; the log has the trace
            import logging

            logging.getLogger("marketlens.assistant").exception("assistant job failed")
            job["status"], job["error"] = "error", f"{type(exc).__name__}: {exc}"
        job["updated"] = time.time()
        job["seconds"] = round(time.time() - job["started"], 1)
        if job["status"] == "done" and kind in ("ask", "swot"):
            remember(kind, job["result"])

    threading.Thread(target=run, name=f"ml-ai-{kind}", daemon=True).start()
    return public(job)


def public(job: dict) -> dict:
    return {k: job.get(k) for k in ("id", "kind", "status", "progress", "partial", "result", "error", "seconds", "doc_id", "isin")} | {
        "elapsed": round(time.time() - job["started"], 1)}


def job(job_id: str) -> dict | None:
    with _jobs_lock:
        j = _jobs.get(job_id)
    return public(j) if j else None


def running(kind: str, **match) -> dict | None:
    with _jobs_lock:
        for j in _jobs.values():
            if j["kind"] == kind and j["status"] == "running" and all(j.get(k) == v for k, v in match.items()):
                return public(j)
    return None


# ----------------------------------------------------------------------------- history (mine, on this Mac)

def remember(kind: str, result: dict) -> None:
    try:
        sqlite.execute("INSERT INTO ai_history (created_at, kind, question, isin, payload) VALUES (?, ?, ?, ?, ?)",
                       (sqlite.utcnow(), kind, (result.get("question") or "")[:300], result.get("isin"),
                        json.dumps(result, default=str)))
        sqlite.execute("DELETE FROM ai_history WHERE id NOT IN (SELECT id FROM ai_history ORDER BY id DESC LIMIT 200)")
    except Exception:                                   # history is a convenience; never fail an answer for it
        pass


def history(limit: int = 30) -> list[dict]:
    rows = sqlite.query("SELECT id, created_at, kind, question, isin FROM ai_history ORDER BY id DESC LIMIT ?", (limit,))
    return rows


def history_item(item_id: int) -> dict | None:
    rows = sqlite.query("SELECT payload FROM ai_history WHERE id = ?", (item_id,))
    return json.loads(rows[0]["payload"]) if rows else None


def clear_history() -> int:
    n = sqlite.query("SELECT count(*) AS n FROM ai_history")[0]["n"]
    sqlite.execute("DELETE FROM ai_history")
    return n
