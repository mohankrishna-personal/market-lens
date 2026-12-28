"""Concall guidance: what management said about the future, quarter by quarter, in its own words.

Plain code picks the sentences (calc/guidance.py): only from people the transcript names as management, never from an
analyst's question. The local model then only LABELS each sentence: is it guidance, about which measure, for which business,
for which period. Every label is checked against the sentence itself, so the words, figures and pages on screen are the
transcript's own. Whether guidance was raised, lowered or maintained is worked out by code, never by the model.
"""
from __future__ import annotations

import json
import re
from datetime import date
from itertools import product

from ..calc import guidance as G
from ..calc.periods import fiscal_label
from ..db import duck
from ..providers import llm
from ..providers.http import Blocked, FetchError
from . import document_sources, documents, grounding

KIND = "guidance"
VERSION = 1                                   # raise when the rules change, so stored results are redone
BATCH = 6                                     # sentences labelled per request: small enough for a small model to keep apart
QUESTION_CHARS = 700
AFTER_CHARS = 220

class Stopped(Exception):
    """The reading was stopped. Calls already finished are kept; the one in hand is not."""


SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
    "id": {"type": "integer"}, "guidance": {"type": "boolean"}, "measure": {"type": "string", "enum": [m for m in G.MEASURES if m not in G.DERIVED]},
    "about": {"type": "string"}, "value": {"type": "string"}, "period": {"type": "string"}},
    "required": ["id", "guidance", "measure", "about", "value", "period"]}}}, "required": ["items"]}

SYSTEM = """You label sentences spoken by the MANAGEMENT of an Indian company on its earnings call. Each has an id, the sentence, and the words before and after it for context (the context is NOT to be labelled).

For each id return:
- guidance: true if the sentence says what the company expects, targets, plans or commits to in the FUTURE, or repeats earlier guidance that still stands ("last quarter, we said INR3,000 crores for FY27 and FY28", "tax rate will be around 25%"). False for results already achieved, facts about today, general remarks, and what an analyst said.
- measure: revenue (an amount), revenue_growth (a % growth), gross_margin, ebitda_margin, pat_margin, net_profit (an amount), profit_growth (a % growth in profit), capex (money to be invested), debt, tax_rate, asset_turnover, return_on_capital (ROCE), share_of_revenue (a business as a % of total sales), capacity (size of a plant), start_date (when a plant, product or supply will be ready or start), order_book, volume, other.
- about: "company" when it is about the whole company; "industry" when the figure is the growth of the industry or market, not the company's own; otherwise the NAME of the business, plant or product, in 1 to 5 words ("CDMO", "Vizag fermentation", "KRKA formulations"), never just "facility" or "revenues". Use the context to know which.
- value: the figure or date copied exactly from the sentence with its unit and words like "around", "over", "at least" ("around INR3,000 crores", "60-plus percentage", "mid-2027", "low to mid-teens", "75 to 100 basis points"). Empty if the sentence has none.
- period: the period the target is for, copied from the sentence or the context ("FY '27", "next 2 years", "by FY '30"). Empty if not said.

If one sentence gives two targets (for example a gross margin and an EBITDA margin), return two items with the same id. Never change or calculate a figure."""


def _turns(doc_id: str) -> list[dict]:
    """The transcript as turns, with a turn that runs over a page break kept with its speaker."""
    pages = [t for _, t in documents.full_text(doc_id)]
    named, asking = documents.management_names(pages), documents.analyst_names(pages)
    rows = duck.rows("SELECT page, seq, speaker, role, text FROM document_chunks WHERE doc_id = ? ORDER BY page, seq", [doc_id])
    out: list[dict] = []
    role: str | None = None
    who: str | None = None
    for r in rows:
        if r["speaker"]:
            who = r["speaker"]
            low = who.lower()
            # Worked out afresh from the cover page's list and the moderator's introductions, not from the library's looser guess.
            if low.startswith("moderator") or low == "operator":
                role = "moderator"
            elif low == "management":
                role = "management"
            elif low in asking:
                role = "analyst"
            elif documents.named_as(who, named):
                role = "management"
            elif named or documents.named_as(who, asking):
                role = "analyst"
            else:
                role = r["role"] if asking else None          # no list to go by: a regular speaker nobody introduced as asking
        out.append({"page": r["page"], "speaker": who, "role": role, "text": r["text"], "continued": not r["speaker"]})
    return out


def _joined(turns: list[dict]) -> list[dict]:
    """A sentence cut by a page break is put back together on the page where it starts."""
    out: list[dict] = []
    for t in turns:
        text = t["text"]
        if out and t["continued"] and out[-1]["speaker"] == t["speaker"] and not re.search(r"[.?!][\"”')]*\s*$", out[-1]["text"]):
            m = re.match(r"(.*?[.?!])(?:\s+(?=[A-Z\"“])|$)", " ".join(text.split()))
            if m:
                out[-1] = {**out[-1], "text": out[-1]["text"] + " " + m.group(1)}
                text = " ".join(text.split())[m.end():]
        if text.strip():
            out.append({**t, "text": text})
    return out


def candidates(doc_id: str) -> list[dict]:
    """Every forward-looking management sentence, with the question it answers."""
    out: list[dict] = []
    question = ""
    seen: set[str] = set()
    for t in _joined(_turns(doc_id)):
        if t["role"] == "analyst":
            said = " ".join(G.sentences(t["text"]))
            question = f"{question} {said}".strip()[-QUESTION_CHARS:]       # the whole exchange: "and for next year?" needs the question before
        elif t["role"] == "moderator":
            question = ""
        elif t["role"] == "management":
            for s, before, after in G.forward_looking(t["text"]):
                if s.lower() not in seen:
                    seen.add(s.lower())
                    out.append({"id": len(out) + 1, "page": t["page"], "speaker": t["speaker"], "sentence": s, "before": before[-300:], "after": after[:AFTER_CHARS],
                                "question": question})
    return out


GENERIC = set("company not named joint venture the of for and in on our its business division segment revenue revenues sales share contribution facility plant unit "
              "capacity phase overall total new commercial project site spend investment guidance limited ltd labs asset assets turn turns "
              "turnover ratio margin margins gross ebitda roce tax rate effective capex capital expenditure debt net production "
              "operations operational".split())


def _subject(about: str, company: str) -> frozenset[str]:
    """The words that tell one business or plant from another; empty means the whole company."""
    own = set(re.findall(r"[a-z0-9]+", company.lower()))
    return frozenset(w.rstrip("s") for w in re.findall(r"[a-z0-9]+", re.sub(r"\bnon[- ]", "non", about.lower())) if w not in GENERIC and w not in own and not w.isdigit())


def said_changes(doc_id: str) -> list[dict]:
    """Where management says outright that it is raising or cutting its guidance, in its own words."""
    out, question = [], ""
    for t in _turns(doc_id):
        if t["role"] == "moderator":
            question = ""
        elif t["role"] == "analyst":
            question = f"{question} {t['text']}"[-QUESTION_CHARS:]
        elif t["role"] == "management":
            for s in G.sentences(t["text"]):
                hit = G.said_change(s, question)
                if hit:
                    out.append({"measure": hit[0], "change": hit[1], "sentence": s, "page": t["page"], "speaker": t["speaker"]})
    return out


def _of_company(about: str) -> bool:
    """The label names no business of its own ("company", "business", "overall revenue")."""
    return about != "not named" and not _subject(about, "")


def _tail(text: str) -> str:
    """The next sentence was kept up to a length: end it at a whole word."""
    return text if len(text) < AFTER_CHARS or re.search(r"[.?!]$", text) else text.rsplit(" ", 1)[0].rstrip(" ,;") + " …"


def _flat(s: str) -> str:
    return re.sub(r"[^a-z0-9.%]+", " ", s.lower()).strip()


def check(raw: dict, c: dict, call: date) -> tuple[dict | None, str | None]:
    """A label is kept only when its figure is in the sentence and fits the measure. Returns (item, reason it was dropped)."""
    if not raw.get("guidance"):
        # Overruled only when code can be sure: a figure, for a year not over yet, with "will", "expect" or "we said" in the sentence.
        fy = G.period(str(raw.get("period") or ""), call)
        if not (raw.get("value") and (re.search(r"\d", str(raw["value"])) or G.worded(str(raw["value"]))) and fy and int(fy[-2:]) >= G.fiscal_year_of(call) % 100
                and (G.RESTATED.search(c["sentence"]) or G.FIRM.search(c["sentence"]))):
            return None, None
    if G.LONG_AGO.search(c["sentence"]):
        return None, "recalling what was said long before"
    measure = str(raw["measure"]) if raw.get("measure") in G.MEASURES else "other"
    value, said, about = (" ".join(str(raw.get(k) or "").split()) for k in ("value", "period", "about"))
    if not said or not (G.period(said, call) or G.when(said, call)):
        year = G.stated_year(c["sentence"])                   # "going forward" says less than the "FY27" beside it
        said = year if not said or G.period(year, call) else said
    elif _flat(said) not in _flat(c["sentence"]) and G.period(G.stated_year(c["sentence"]), call):
        said = G.stated_year(c["sentence"])                   # the sentence's own year, not one from the question
    context = f"{c['question']} {c['before']} {c['sentence']} {c.get('after') or ''}"
    if value and not grounding.numbers_supported(value, c["sentence"]) and _flat(value) not in _flat(c["sentence"]):
        value = G.anchor(value, c["sentence"])                # right figure, not letter for letter: take the sentence's own words
    elif value and grounding.numbers_supported(value, c["sentence"]):
        value = ""                                            # not what was said: the quotation stays, the figure goes
    if re.match(r"(?:the )?(?:last|past|previous)\b", said, re.I):
        said = ""                                             # "our average of the last 6 years" is not when the target is for
    if said and _flat(said) not in _flat(f"{c['question']} {c['before']} {c['sentence']}"):
        said = ""
    value = G.with_end(G.against_target(c["sentence"]) or value, c["sentence"])
    named = _subject(about, "")
    if named and not any(w in re.sub(r"\bnon[- ]", "non", context.lower()) for w in named):
        about = "not named"                                   # a business the passage never mentions
    if about.lower() == "company" and re.search(r"\bthat (?:inr|rs|usd|\$|\d[\d,.]* ?(?:crore|cr\b|million|mn\b))", c["sentence"], re.I):
        about = "not named"                                   # "that INR200 crores": something said earlier, not the whole company
    if _of_company(about) and G.about_something_else(measure, c["sentence"], value, c["question"]):
        about = "not named"
    if value and G.MIGHT_HAVE_BEEN.search(c["sentence"]):
        return None, "what might have been, not what is expected"
    if measure in G.GROWTH and re.search(r"\d", value) and (G.figure(value) or G.Figure(0, 0, "")).unit == "INR_CR":
        measure = "revenue" if measure == "revenue_growth" else "net_profit"          # an amount is not a rate of growth
    if measure in G.GROWTH or (measure == "volume" and "%" in value and G.names_growth(c["sentence"])):
        measure = G.growth_kind(measure, c["sentence"], value, c["question"], c["before"])
    if measure in G.MARGINS:
        measure = G.margin_kind(measure, c["sentence"], c["question"], c["before"]) or "other"
    if _of_company(about) and G.part_of_the_whole(measure, c["sentence"], value, c["before"]):
        about = "not named"
    if not G.fits(measure, c["sentence"], f"{c['question']} {c['before']}"):
        loose = G.figure(value) if value else None
        measure = (G.refile(loose.unit, context) if loose else None) or "other"
    if measure in ("other", "revenue") and "%" in value and G.is_share_of_sales(c["sentence"]):
        measure = "share_of_revenue"
    if G.already_done(c["sentence"], value):
        return None, "the figure is a result already achieved"
    if value and measure in (G.GROWTH | G.MARGINS | {"revenue", "net_profit"}) and not G.looks_ahead(c["sentence"], c["before"], c["question"]):
        return None, "nothing in it looks ahead"
    if measure == "net_profit" and re.search(r"\d", value) and not re.search(
            r"\b(?:profits?|pat|earnings|bottom[- ]?line)\b[^.;]{0,45}$", c["sentence"][:c["sentence"].lower().find(value.lower())], re.I) and not re.match(
            r"\s*(?:of |in |as |on )?(?:the |net |our )?(?:profits?|pat|earnings|bottom[- ]?line)\b", c["sentence"][c["sentence"].lower().find(value.lower()) + len(value):], re.I):
        measure = "other"                                     # "profitable once we reach that INR10,000 crores mark" is not a profit of that much
    fig = G.figure(value) if value and measure != "start_date" else None
    if measure in G.MARGINS:
        fig = G.as_points(fig, c["sentence"], value)
    if fig is None and measure == "asset_turnover" and value:
        fig = G.figure(f"{value}x")                           # "a little over 1.0": a turnover ratio has no unit of its own
    if measure in ("capacity", "volume", "other") and value and not fig and G.when(value, call) and G.fits("start_date", c["sentence"]):
        measure = "start_date"                                # "operational by the end of 2026" is a date, whatever it was filed under
    if measure == "volume" and fig and fig.unit == "KL":
        measure = "capacity"
    if fig and measure in G.UNITS and fig.unit not in G.UNITS[measure]:
        measure, fig = "other", None                          # a percentage cannot be capex: do not file it under the wrong heading
    window = G.when(value or said, call) if measure == "start_date" else None
    fy = G.period(said, call)
    if fy and measure != "start_date" and int(fy[-2:]) < G.fiscal_year_of(call) % 100:
        return None, "about a year that was already over"
    if value and not fy and not window and G.LOOSE.search(c["sentence"]) and not G.FIRM.search(c["sentence"]):
        return None, "only a possibility, with no period"
    if measure == "start_date" and not value and not said:
        window = G.when(c["sentence"], call)
    if measure == "start_date" and not window:
        measure = "other"                                     # "3 to 4 years": a length of time, not a date
    if value and not fig and not window and measure in G.UNITS and (
            G.when(value, call) or re.search(r"\b(?:years?|months?|quarters?|fy|by 20)\b", value, re.I)):
        value = ""                                            # "4, 5 years" is how long it takes, not how much
    if measure == "capacity" and not fig and not re.search(r"\b(?:million|billion|units|tablets|lakhs?)\b", value, re.I):
        value = ""                                            # "2 products" or "Phase 1 capacity" is not a size
    if value and not re.search(r"\d", value) and not window and not fig:
        value = ""                                            # "good growth" is not a figure: the quotation says it
    if not value and not window and not G.DIRECTION.search(c["sentence"]):
        return None, "no figure, date or direction"
    if measure == "other" and not (re.search(r"\d", value) and G.CUE.search(c["sentence"])):
        return None, "no figure or date for a measure this table follows"
    horizon = G.horizon(said, c["sentence"], call)
    # From April to December "we are targeting ₹2,800 crore" means the year in hand; from January it could be either.
    implied = f"FY{G.fiscal_year_of(call) % 100:02d}" if not fy and horizon == "near" and call.month >= 4 else None
    return {"measure": measure, "about": about or "company", "value": value, "period_said": said, "implied": implied, "basis": G.basis_of(c["sentence"], value),
            "period": fy if measure != "start_date" else None,
            "figure": fig.as_dict() if fig else None, "window": [d.isoformat() for d in window] if window else None,
            "reaffirmed": next((s for s in (c["sentence"], c["before"]) if G.REAFFIRMED.search(s)), None),
            "not_committed": G.held_back(c["sentence"], value), "milestone": G.milestone(c["sentence"]), "horizon": horizon,
            "added": bool(value and G.ADDED.search(c["sentence"])), "page": c["page"], "speaker": c["speaker"], "sentence": c["sentence"],
            "after": _tail(c.get("after") or "")}, None


def extract(doc_id: str, progress=None, stopped=None) -> dict:
    """Label one transcript's forward-looking sentences and store the result."""
    say = progress or (lambda *_: None)
    doc = documents.get(doc_id)
    if doc is None:
        raise documents.DocumentError("That document is not in the library.")
    if doc["status"] != "ready" or doc["doc_type"] != "concall_transcript":
        raise documents.DocumentError("Guidance is read from concall transcripts with readable text.")
    call = (doc.get("published_at") or doc.get("period_end") or doc["added_at"])
    call = call.date() if hasattr(call, "date") else call
    found = candidates(doc_id)
    eng = llm.engine()
    labels: list[dict] = []
    seconds, model = 0.0, ""
    queue = [found[i:i + BATCH] for i in range(0, len(found), BATCH)]
    total = len(found)
    done = 0
    while queue:
        if stopped and stopped():
            raise Stopped
        batch = queue.pop(0)
        say(f"{doc.get('period_label') or 'Transcript'}: reading sentence {done + 1} of {total}", None)
        body = "\n\n".join(f"id {c['id']}\nContext: {(c['question'] + ' ... ') if c['question'] else ''}{c['before'] or '(none)'}\nSentence: {c['sentence']}"
                           + (f"\nWords after it: {c['after']}" if c["after"] else "")
                           for c in batch)
        reply = eng.chat(SYSTEM, f"Company: {doc.get('company') or 'the company'}. Call held on {call:%d %B %Y}.\n\n{body}", schema=SCHEMA,
                         max_tokens=140 * len(batch) + 300)
        seconds += reply.seconds
        model = reply.model
        data = llm.parse_json(reply.text)
        if data is None and len(batch) > 1:
            half = len(batch) // 2
            queue[:0] = [batch[:half], batch[half:]]
            continue
        done += len(batch)
        ids = {c["id"] for c in batch}
        labels += [r for r in (data or {}).get("items") or [] if isinstance(r, dict) and r.get("id") in ids]
    out = {"version": VERSION, "sentences": found, "labels": labels, "seconds": round(seconds, 1), "call_date": call.isoformat()}
    duck.cursor().execute("INSERT OR REPLACE INTO document_summaries VALUES (?, ?, ?, ?, ?, ?)",
                          [doc_id, KIND, duck.now(), getattr(eng, "name", "ollama"), model, json.dumps(out)])
    return stored(doc_id) or {}


def judge(sentences: list[dict], labels: list[dict], call: date) -> dict:
    """The model's labels after the checks. Run each time they are read, so a better check never needs the model again."""
    items: list[dict] = []
    dropped: list[dict] = []
    by_id = {c["id"]: c for c in sentences}
    given = {(r["id"], r.get("measure")) for r in labels}
    both = [{**r, "measure": m, "value": v} for r in labels if r.get("guidance") and r.get("measure") in ("gross_margin", "ebitda_margin")
            for m, v in G.margins(by_id[r["id"]]["sentence"]).items() if (r["id"], m) not in given]        # the second of two margins in one sentence
    both += [{**r, "measure": "start_date", "value": r["period"], "period": ""} for r in labels           # "a 400 KL plant, operational by the end of 2026"
             if r.get("guidance") and r.get("measure") == "capacity" and r.get("period") and (r["id"], "start_date") not in given
             and G.when(r["period"], call) and G.fits("start_date", by_id[r["id"]]["sentence"])]
    both += [{**r, "value": twin} for r in labels if r.get("guidance") and r.get("measure") in (G.GROWTH | G.MARGINS)
             for twin in [G.consolidated_twin(by_id[r["id"]]["sentence"], str(r.get("value") or ""))]
             if twin and not any(o["id"] == r["id"] and o.get("value") == twin for o in labels)]
    for raw in sorted(labels + both, key=lambda r: r["id"]):
        c = by_id[raw["id"]]
        item, why = check(raw, c, call)
        if item and not any(all(i[k] == item[k] for k in ("sentence", "measure", "value")) for i in items):
            items.append(item)
        elif why:
            dropped.append({"sentence": c["sentence"], "page": c["page"], "reason": why})
    for i in items:                                           # the same amount given for a named business elsewhere in the call is that business's
        if i["figure"] and not _subject(i["about"], ""):
            twin = next((o for o in items if o is not i and o["measure"] == i["measure"] and o["figure"] == i["figure"] and _subject(o["about"], "")), None)
            if twin and i["measure"] in ("capex", "revenue"):
                i["about"] = twin["about"]
    return {"items": items, "dropped": dropped, "considered": len(sentences), "unread": len(set(by_id) - {r["id"] for r in labels})}


def stored(doc_id: str) -> dict | None:
    row = duck.one("SELECT created_at, model, payload FROM document_summaries WHERE doc_id = ? AND kind = ?", [doc_id, KIND])
    if not row:
        return None
    out = json.loads(row["payload"])
    if out.get("version") != VERSION:
        return None
    return {**judge(out["sentences"], out["labels"], date.fromisoformat(out["call_date"])), "call_date": out["call_date"],
            "seconds": out["seconds"], "created_at": row["created_at"], "model": row["model"]}



# ----------------------------------------------------------------------------- the quarters side by side

def _alike(a: frozenset[str], b: frozenset[str]) -> bool:
    if not a or not b:
        return a == b
    return len(a & b) / min(len(a), len(b)) >= 0.5


def _overlap(a: str, b: str) -> float:
    x, y = set(re.findall(r"[a-z0-9]{3,}", a.lower())), set(re.findall(r"[a-z0-9]{3,}", b.lower()))
    return len(x & y) / len(x | y) if x | y else 0.0


def _against(measure: str, old: list[dict], new: list[dict]) -> dict:
    """How this quarter's items compare with an earlier quarter's: the closest pair that can be compared, else why none can."""
    pairs = sorted(product(old, new), key=lambda p: (p[0]["period"] == p[1]["period"], _overlap(p[0]["sentence"], p[1]["sentence"])), reverse=True)
    results = [(G.compare(measure, a, b), a, b) for a, b in pairs]
    best = next((r for r in results if r[0]["change"]), results[0])
    return {**best[0], "from": best[1]["value"] or None, "to": best[2]["value"] or None}


def filed_size(isins: list[str]) -> dict[str, dict]:
    """Each company's own filed size: sales of the last four quarters, operating margin and sales growth. Used only to catch a business's
    figure standing in for the company's; a company without filed results is simply not checked."""
    if not duck.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = 'screener_snapshot'"):
        return {}                                             # not built yet
    rows = duck.rows("SELECT isin, sales, sales_latest_quarter, opm, sales_growth, is_financial FROM screener_snapshot WHERE isin IN (SELECT unnest(?))", [isins])
    num = lambda v: None if v is None or v != v else float(v)                         # noqa: E731
    return {r["isin"]: {"sales": num(r["sales"]), "opm": num(r["opm"]), "sales_growth": num(r["sales_growth"]), "is_financial": bool(r["is_financial"])} for r in rows
            # A year smaller than its own latest quarter would allow is a fault in the source: nothing is judged by it.
            if not (num(r["sales"]) and num(r["sales_latest_quarter"]) and float(r["sales"]) < 1.5 * float(r["sales_latest_quarter"]))}


def _transcripts(isin: str) -> list[dict]:
    """The library's transcripts of this company, one a quarter (the latest filed), newest quarter first."""
    docs = [d for d in documents.listing(isin, "concall_transcript")["documents"] if d.get("period_end") and d.get("period_type") == "Q"]
    docs.sort(key=lambda d: (str(d["period_end"]), str(d.get("published_at") or "")), reverse=True)
    out: dict[str, dict] = {}
    for d in docs:
        out.setdefault(str(d["period_end"]), d)
    return list(out.values())


def table(isin: str, quarters: int = 5) -> dict:
    sec = duck.one("SELECT isin, name, nse_symbol FROM securities WHERE isin = ?", [isin])
    if not sec:
        raise documents.DocumentError("That company is not in the security master.")
    docs = _transcripts(isin)[:quarters][::-1]                                       # oldest first, as it reads
    columns, read, said = [], [], []
    for d in docs:
        g = stored(d["id"])
        columns.append({"period": fiscal_label("Q", d["period_end"]), "period_end": d["period_end"], "doc_id": d["id"],
                        "published_at": d.get("published_at"), "readable": d["status"] == "ready", "read": g is not None,
                        "considered": g["considered"] if g else None, "found": len(g["items"]) if g else None,
                        "dropped": len(g["dropped"]) if g else None, "unread": g["unread"] if g else None, "model": g["model"] if g else None})
        read.append(g["items"] if g else [])
        said.append(said_changes(d["id"]) if g else [])
    rows: list[dict] = []
    filed = filed_size([isin]).get(isin, {})
    for q, items in enumerate(read):
        for it in items:
            if it["figure"] and _of_company(it["about"]) and G.out_of_scale(it["measure"], it["figure"], it["horizon"], filed):
                it = {**it, "about": "not named"}             # one business's figure: the company's own filed results rule it out
            subject = _subject(it["about"], sec["name"] or "")
            unnamed = not subject and (it["measure"] in ("capacity", "start_date") or it["about"] == "not named")
            row = next((r for r in rows if r["measure"] == it["measure"] and _alike(r["_subject"], subject) and (r["about"] == "Not named") == unnamed), None)
            if row is None:
                row = {"measure": it["measure"], "label": G.MEASURES[it["measure"]], "about": it["about"] if subject else "Not named" if unnamed else "Company",
                       "_subject": subject, "cells": [{"items": [], "change": None, "why": None, "against": None, "said": None} for _ in read]}
                rows.append(row)
            cell = row["cells"][q]["items"]
            twin = next((i for i in cell if it["value"] and i["figure"] == it["figure"] and i["window"] == it["window"] and i["period"] == it["period"]
                         and (it["figure"] or it["window"])), None)
            if twin is None:
                cell.append({**it, "also": []})
            elif it["page"] not in (twin["page"], *twin["also"]):
                twin["also"].append(it["page"])                                    # said again later in the same call
    for row in rows:
        # A plant or date the passage does not name could be any of them: listed, never lined up as if it were one.
        row["comparable"] = row["measure"] != "other" and row["about"] != "Not named"
        for q, cell in enumerate(row["cells"]):
            before = [k for k in range(q - 1, -1, -1) if row["cells"][k]["items"]]
            if not cell["items"] or not before or not row["comparable"]:
                continue
            for k in before:                                  # the latest earlier call that gave something to compare with
                result = _against(row["measure"], row["cells"][k]["items"], cell["items"])
                if result["change"] or result["why"] not in G.NOTHING_TO_COMPARE:
                    cell.update(result, against=columns[k]["period"])
                    break
            own = next((x for x in said[q] if x["measure"] == row["measure"] and not row["_subject"]), None)
            if own and not cell["change"]:                    # the figures cannot be compared, but management says which way it went
                cell.update(change=own["change"], why=None, said={k: own[k] for k in ("sentence", "page", "speaker")})
        row.pop("_subject")
    order = list(G.MEASURES)
    rows.sort(key=lambda r: (r["measure"] == "other", not r["comparable"], -sum(bool(c["items"]) for c in r["cells"]), order.index(r["measure"]), r["about"].lower()))
    return {"isin": isin, "symbol": sec["nse_symbol"], "company": sec["name"], "columns": columns, "rows": rows,
            "pending": sum(1 for c in columns if c["readable"] and not c["read"]),
            "note": "Every sentence is management's own, copied from the transcript the company filed with NSE. The AI on this Mac only sorted "
                    "them by subject, and it can misfile or miss some: open the page to check. Raised, lowered and maintained are worked out by "
                    "comparing the figures, and only when both calls give one for the same thing and period."}


def companies() -> list[dict]:
    """Companies with at least one transcript read for guidance."""
    return duck.rows("SELECT d.isin, any_value(s.nse_symbol) AS symbol, any_value(s.name) AS name, count(DISTINCT d.period_end) AS quarters, "
                     "max(d.period_end) AS latest FROM document_summaries x JOIN documents d ON d.id = x.doc_id JOIN securities s ON s.isin = d.isin "
                     "WHERE x.kind = ? GROUP BY d.isin ORDER BY name", [KIND])


def latest_calls(listed: list[dict], quarters: int) -> list[dict]:
    """The newest transcript filed in each of the latest quarters (a corrected filing replaces the first one)."""
    out: dict[tuple[int, int], dict] = {}
    for i in sorted(listed, key=lambda x: x["published_at"], reverse=True):
        out.setdefault((i["published_at"].year, (i["published_at"].month - 1) // 3), i)
    return list(out.values())[:quarters]


def build(isin: str, quarters: int = 5, progress=None, stopped=None) -> dict:
    """Fetch the latest transcripts the company has filed, read those not read yet, and return the table."""
    from ..ingest import filings

    say = progress or (lambda *_: None)
    sec = duck.one("SELECT nse_symbol FROM securities WHERE isin = ?", [isin]) or {}
    notes: list[str] = []
    if sec.get("nse_symbol"):
        say("Looking for transcripts on NSE", None)
        # Always the full two years: it is one request, and the daily market-wide feed leaves recent notices that say nothing about older ones.
        try:
            filings.load_company_announcements(isin, sec["nse_symbol"], days=730)
        except (Blocked, FetchError) as exc:
            notes.append(f"NSE's announcements could not be checked just now ({str(exc)[:80]}), so a newer transcript may be missing.")
    listed = [i for i in document_sources.available(isin)["items"] if i["kind"] == "concall_transcript"]
    wanted = latest_calls(listed, quarters)
    want = [i["key"] for i in wanted if not i["doc_id"]]
    if want:
        say(f"Fetching {len(want)} transcript{'s' if len(want) > 1 else ''} from NSE", None)
        for e in document_sources.fetch(isin, want)["errors"]:
            notes.append(f"One transcript could not be fetched: {e['reason']}.")
    docs = _transcripts(isin)[:quarters]
    if not docs:
        notes.append("No concall transcript was found for this company in NSE's announcements of the last two years.")
    todo = [d for d in docs if d["status"] == "ready" and stored(d["id"]) is None]
    for n, d in enumerate(todo, 1):
        extract(d["id"], lambda text, partial=None, n=n: say(f"Call {n} of {len(todo)}. {text}", partial), stopped)
    return {**table(isin, quarters), "notes": notes}
