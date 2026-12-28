"""Concall guidance for many companies at once: sales, margin and profit by quarter, one figure a cell, with what changed.

Built from the readings `services/guidance.py` stores; it never runs the model itself except through the reading queue.
Only what management said about the whole company is used: a business's, a plant's or the industry's figure never stands in.
"""
from __future__ import annotations

import re
import threading
from datetime import date, datetime
from typing import Any

from ..calc import guidance as G
from ..calc.periods import fiscal_label
from ..db import duck, sqlite
from . import documents, guidance
from .document_sources import previous_quarter_end

MAX_QUARTERS = 8
SHORTLIST = "guidance_shortlist"
NONE_FOUND = "guidance_none_found_2y"          # (an earlier key held days when only recent notices were checked) isin -> the day NSE was checked and had no transcript
SUFFIX = {"ebitda_margin": "EBITDA", "gross_margin": "gross", "pat_margin": "PAT", "margin": "margin", "ebitda_growth": "EBITDA", "aum_growth": "AUM"}
AHEAD = {"near": 0, "next": 1, "long": 2, "quarter": 3}            # this year first, then further out; one quarter tells least
CLEAR = {"sales": r"revenue|top[- ]?line|sales|\baum\b|loan", "margin": r"ebitda|gross", "profit": r"\bpat\b|profit|ebitda|bottom[- ]?line"}
PART_WORDS = {"project", "projects", "segment", "division", "plant", "facility", "unit"}
_cache: dict[tuple[str, str], dict] = {}
_cache_lock = threading.Lock()


# ----------------------------------------------------------------------------- one call

def _reading(doc_id: str, created_at: datetime) -> dict:
    """A call's checked statements and stated changes, kept in memory until the call is read again."""
    key = (doc_id, str(created_at))
    with _cache_lock:
        hit = _cache.get(key)
    if hit is None:
        g = guidance.stored(doc_id)
        hit = {"items": g["items"], "said": guidance.said_changes(doc_id)} if g else {"items": None, "said": []}
        with _cache_lock:
            if len(_cache) > 4000:
                _cache.clear()
            _cache[key] = hit
    return hit


def _whole_company(item: dict, company: str, filed: dict) -> bool:
    if item["about"] == "not named" or guidance._subject(item["about"], company) or set(item["about"].lower().split()) & PART_WORDS:
        return False
    return not (item["figure"] and G.out_of_scale(item["measure"], item["figure"], item["horizon"], filed))


def _usual(row: str, calls: list[dict | None], company: str, filed: dict) -> list[str]:
    """The row's kinds of figure, the one given on the most calls first, so that a row compares like with like as far as it can:
    a company that guides to an amount of revenue is followed on that amount, not on growth in one call and an amount in the next."""
    given = {k: 0 for k in dict.fromkeys(_kind(m) for m in G.GRID[row])}
    last = dict.fromkeys(given, -1)
    for q, call in enumerate(calls):
        kinds = {_kind(i["measure"]) for i in (call or {}).get("items") or [] if i["measure"] in G.GRID[row] and i["figure"]
                 and i["horizon"] in ("near", "next") and _fits(row, i) and _whole_company(i, company, filed)}
        for k in kinds:
            given[k] += 1
            last[k] = q
    order = list(given)
    return sorted(order, key=lambda k: (-given[k], -last[k], order.index(k)))              # a tie goes to the kind used most recently


def _fits(row: str, i: dict) -> bool:
    """An amount must be called revenue or profit in the sentence itself: "INR40 crores" of something else is easily misfiled."""
    return i["measure"] not in ("revenue", "net_profit") or not i["figure"] or bool(re.search(CLEAR[row], i["sentence"], re.I))


def _rank(row: str, usual: list[str], item: dict) -> tuple:
    """The statement that best answers "what did they guide for this row": a figure, for the year ahead, of the kind this company usually
    gives, for the whole group, naming it outright, with its year, and said as guidance. Earlier in the call wins a tie."""
    s = item["sentence"]
    return (item["figure"] is None, AHEAD[item["horizon"]], usual.index(_kind(item["measure"])), item["basis"] == "S", not re.search(CLEAR[row], s, re.I),
            bool(item["not_committed"]), bool(G.RECALLED.search(s)), not item["period"], not re.search(r"guid|expect|target|outlook|project", s, re.I), item["page"])


def _pick(row: str, usual: list[str], items: list[dict], company: str, filed: dict) -> tuple[dict | None, list[dict]]:
    mine = sorted((i for i in items if i["measure"] in G.GRID[row] and _whole_company(i, company, filed) and _fits(row, i)), key=lambda i: _rank(row, usual, i))
    return (mine[0], mine) if mine else (None, [])


def _kind(measure: str) -> str:
    """"Margin" with no kind given usually means EBITDA margin on these calls; the cell still says they did not name it."""
    return "ebitda_margin" if measure == "margin" else measure


def _view(item: dict) -> dict:
    text = G.show(item["figure"], item["value"])
    suffix = SUFFIX.get(item["measure"], "") if text else ""
    if text and item["measure"] == "revenue":
        suffix = "sales"
    end = (item["figure"] or {}).get("end")
    if text and end:
        suffix = f"{suffix}, {end} end".lstrip(", ")
    return {"text": text, "suffix": suffix, "measure": item["measure"], "label": G.MEASURES[item["measure"]], "horizon": item["horizon"],
            "year": item["period"], "approx": bool((item["figure"] or {}).get("approx")), "figure": item["figure"],
            "said_as": item["value"], "period_said": item["period_said"], "basis": item["basis"], "sentence": item["sentence"], "after": item["after"],
            "page": item["page"], "speaker": item["speaker"], "not_committed": item["not_committed"]}


def _cells(row: str, calls: list[dict | None], company: str, filed: dict) -> list[dict | None]:
    """One row of one company, oldest call first. Each figure is compared with the latest earlier one of the same kind."""
    out: list[dict | None] = []
    usual = _usual(row, calls, company, filed)
    picks: list[tuple[int, dict]] = []                        # every earlier figure of this row, with its call
    for q, call in enumerate(calls):
        if not call or call["items"] is None:
            out.append(None)
            continue
        best, mine = _pick(row, usual, call["items"], company, filed)
        if best is None:
            out.append(None)
            continue
        cell: dict[str, Any] = {**_view(best), "change": None, "against": None, "earlier": None, "why": None, "rolled": False, "said": None}
        seen = [best["figure"]]
        others = []
        for i in mine[1:]:
            if i["figure"] and i["figure"] not in seen:
                seen.append(i["figure"])
                others.append(_view(i))
        cell["others"] = others
        shown: list[dict] = []
        for i in mine:                                        # one sentence is listed once for each figure it gives, not again without one
            if any(i["sentence"] == s["sentence"] and (not i["figure"] or i["figure"] == s["figure"]) for s in shown):
                continue
            shown.append(i)
        cell["statements"] = [_view(i) for i in shown]
        if best["figure"]:
            for k, old in sorted(picks, key=lambda p: -p[0]):       # the latest call first, its main statement before its others
                if _kind(old["measure"]) != _kind(best["measure"]):
                    continue
                c = G.compare_rate(best["measure"], old, best)
                if c["change"]:
                    if old["measure"] != best["measure"]:
                        c["why"] = " ".join(filter(None, [f"{c['why']}." if c["why"] else "", "They said only \"margin\" once, taken here as EBITDA margin"]))
                    cell.update(change=c["change"], why=c["why"], rolled=c["rolled"], against=calls[k]["period"], earlier=_view(old)["text"])  # type: ignore[index]
                    break
                if cell["why"] is None:
                    cell.update(why=c["why"], against=calls[k]["period"], earlier=_view(old)["text"])       # type: ignore[index]
            if cell["change"] in ("raised", "lowered") and best["reaffirmed"]:
                # They say nothing has changed. The call where it did change may not have been read, or gave no figure we could read.
                cell.update(change="maintained", said={"sentence": best["reaffirmed"], "page": best["page"], "speaker": best["speaker"], "measure": best["measure"]})
            read_before = any(c is not None and c["items"] is not None for c in calls[:q])
            if cell["change"] is None and read_before:
                own = next((x for x in call["said"] if x["measure"] in G.GRID[row]), None)
                if own:
                    cell.update(change=own["change"], said=own)
                else:
                    cell["change"] = "new"                    # the first figure of this kind in the calls read
            for i in mine:                                    # keep the main figure of each kind for the next call to be set against
                if i["figure"] and not any(k == q and p["measure"] == i["measure"] and p["horizon"] == i["horizon"] and p["basis"] == i["basis"] for k, p in picks):
                    picks.append((q, i))
        out.append(cell)
    return out


# ----------------------------------------------------------------------------- lists

def shortlist() -> list[str]:
    return list(sqlite.get_setting(SHORTLIST, []) or [])


def star(isin: str, on: bool) -> list[str]:
    now = [i for i in shortlist() if i != isin] + ([isin] if on else [])
    sqlite.set_setting(SHORTLIST, now)
    return now


def lists() -> list[dict]:
    """The lists a grid can show, with their sizes."""
    from . import portfolio

    out = [{"key": "read", "label": "All companies read", "kind": "read"}, {"key": "shortlist", "label": "My shortlist", "kind": "shortlist"}]
    out += [{"key": f"portfolio:{p['id']}", "label": f"Portfolio: {p['name']}", "kind": "portfolio"} for p in portfolio.list_portfolios()]
    out += [{"key": f"watchlist:{w['id']}", "label": f"Watchlist: {w['name']}", "kind": "watchlist"}
            for w in sqlite.query("SELECT id, name FROM watchlists ORDER BY position, name")]
    return out


def members(key: str) -> list[str]:
    from . import portfolio

    kind, _, number = key.partition(":")
    if key == "read":
        return [c["isin"] for c in guidance.companies()]
    if key == "shortlist":
        return shortlist()
    if kind == "portfolio" and number.isdigit():
        return [h["isin"] for h in portfolio.summary(int(number))["holdings"] if h.get("isin") and not h["isin"].startswith("INF")]
    if kind == "watchlist" and number.isdigit():
        return [r["isin"] for r in sqlite.query("SELECT isin FROM watchlist_items WHERE watchlist_id = ? ORDER BY position", (int(number),))]
    raise ValueError("Unknown list.")


# ----------------------------------------------------------------------------- the grid

def grid(key: str = "read") -> dict:
    isins = list(dict.fromkeys(members(key)))
    starred = shortlist()
    empty: dict[str, Any] = {"list": key, "quarters": [], "companies": [], "lists": lists(), "shortlist": starred, "queue": queue_state()}
    if not isins:
        return empty
    names = {r["isin"]: r for r in duck.rows(
        "SELECT isin, nse_symbol AS symbol, name, industry FROM securities WHERE isin IN (SELECT unnest(?))", [isins])}
    docs = duck.rows(
        "SELECT d.id, d.isin, d.period_end, d.published_at, d.status, x.created_at AS read_at FROM documents d LEFT JOIN document_summaries x "
        "ON x.doc_id = d.id AND x.kind = ? WHERE d.doc_type = 'concall_transcript' AND d.period_type = 'Q' AND d.period_end IS NOT NULL "
        "AND d.isin IN (SELECT unnest(?)) ORDER BY d.published_at DESC NULLS LAST", [guidance.KIND, isins])
    by: dict[str, dict[date, dict]] = {}
    for doc in docs:
        by.setdefault(doc["isin"], {}).setdefault(doc["period_end"], doc)                    # the latest filing of a quarter's call
    ends = {e for quarters in by.values() for e in quarters}
    quarters: list[date] = []
    if ends:
        q = max(ends)
        while len(quarters) < MAX_QUARTERS and q >= min(ends):
            quarters.append(q)
            q = previous_quarter_end(q)
    quarters.reverse()
    filed = guidance.filed_size(isins)
    none_found = sqlite.get_setting(NONE_FOUND, {}) or {}
    companies = []
    for isin in isins:
        sec = names.get(isin)
        if not sec:
            continue
        calls: list[dict | None] = []
        for q in quarters:
            d = by.get(isin, {}).get(q)
            r = _reading(d["id"], d["read_at"]) if d and d["read_at"] else {"items": None, "said": []}
            calls.append({**r, "period": fiscal_label("Q", q), "doc_id": d["id"], "published_at": d["published_at"], "readable": d["status"] == "ready"}
                         if d else None)
        read = [c for c in calls if c and c["items"] is not None]
        companies.append({
            "isin": isin, "symbol": sec["symbol"], "name": sec["name"], "sector": sec["industry"], "starred": isin in starred,
            "calls": [None if c is None else {"doc_id": c["doc_id"], "published_at": c["published_at"], "read": c["items"] is not None} for c in calls],
            "none_on": None if read else none_found.get(isin), "read": len(read), "unread": sum(1 for c in calls if c and c["readable"] and c["items"] is None),
            "rows": {row: _cells(row, calls, sec["name"] or "", filed.get(isin, {})) for row in G.GRID}})
    return {**empty, "quarters": [{"period": fiscal_label("Q", q), "period_end": q} for q in quarters], "companies": companies}


# ----------------------------------------------------------------------------- reading many companies

_stop = threading.Event()
JOB = "guidance-queue"


def queue_state() -> dict | None:
    from . import assistant

    return assistant.running(JOB)


def read_many(isins: list[str], quarters: int, progress=None) -> dict:
    """Read each company in turn. Stopping keeps every call already finished; a company that fails does not end the run."""
    say = progress or (lambda *_: None)
    done, failed = [], []
    for n, isin in enumerate(isins, 1):
        if _stop.is_set():
            break
        name = duck.scalar("SELECT COALESCE(nse_symbol, name) FROM securities WHERE isin = ?", [isin]) or isin
        try:
            out = guidance.build(isin, quarters, lambda text, partial=None, n=n, name=name: say(f"{name} ({n} of {len(isins)}). {text}", partial), _stop.is_set)
            done.append({"isin": isin, "symbol": name, "calls": sum(1 for c in out["columns"] if c["read"]), "notes": out["notes"]})
            if not out["columns"] and not any("could not be" in n for n in out["notes"]):
                sqlite.set_setting(NONE_FOUND, {**(sqlite.get_setting(NONE_FOUND, {}) or {}), isin: date.today().isoformat()})
        except guidance.Stopped:
            break
        except documents.DocumentError as exc:
            failed.append({"isin": isin, "symbol": name, "reason": str(exc)})
    return {"done": done, "failed": failed, "stopped": _stop.is_set(), "asked": len(isins)}


def start(isins: list[str], quarters: int = 5) -> dict:
    from . import assistant

    running = queue_state()
    if running:
        return running
    _stop.clear()
    return assistant.start(JOB, lambda progress: read_many(isins, quarters, progress))


def stop() -> bool:
    _stop.set()
    return queue_state() is not None
