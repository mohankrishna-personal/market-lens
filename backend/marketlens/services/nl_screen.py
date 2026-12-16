"""Plain English -> the screener's query language.

The model only proposes a query. It is then compiled by the same compiler as a typed query (so
nothing it writes can reach SQL), a failed compile is handed back to it once or twice with the
compiler's message, and the result is SHOWN, never run: I press Run myself. Thresholds the model
picked on its own (a number I did not say) are listed as its assumptions.
"""
from __future__ import annotations

import re

from ..providers import llm
from ..screener import engine, presets
from ..screener import fields as F
from . import grounding

MAX_ATTEMPTS = 3

SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string"},
        "explanation": {"type": "string"},
        "not_possible": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["query", "explanation", "not_possible"],
}

SYSTEM = """You turn an investor's plain-English request into ONE query in the Market Lens screener language. You do not answer the request and you never name companies.

Language:
- Conditions compare a field with a number or another field:  ROCE > 20   |   Quarterly sales growth > Sales growth 3Years
- Join conditions with AND, OR and brackets:  Market Cap > 500 AND (ROCE > 20 OR ROE > 18)
- Arithmetic is allowed:  Profit after tax / Sales * 100 > 10
- Use ONLY field names from the list below, spelled exactly. Percentages are plain numbers (20 means 20%). Market Cap, Sales and profit are in Rs crore.
- No text conditions, no sorting, no dates, no functions.

Rules:
- Use the user's own numbers. If the user gave no number for something ("high ROCE", "low debt"), pick a common threshold and say in `explanation` that it is your assumption.
- "Improving", "rising", "expanding" over years: compare a short look-back with a longer one (for example ROCE > ROCE 3Years, or ROCE 3Years > ROCE 5Years).
- If part of the request cannot be expressed with these fields, leave it out and list it in `not_possible`. Never invent a field.
- `explanation`: one or two plain sentences saying what the query selects.

Fields by group:
{fields}

Examples:
{examples}"""


def _field_list() -> str:
    groups: dict[str, list[str]] = {}
    for f in F.FIELDS.values():
        if f.kind != "number" or not f.available:
            continue
        groups.setdefault(f.category, []).append(f.name)
    return "\n".join(f"{cat}: {', '.join(names)}" for cat, names in groups.items())


def _examples() -> str:
    picks = [p for p in presets.PRESETS if len(p["query"]) < 170][:10]
    lines = [f'Request: {p["description"]}\nQuery: {p["query"]}' for p in picks]
    lines.append("Request: companies with improving ROCE and positive free cash flow\nQuery: ROCE > ROCE 3Years AND Free cash flow > 0")
    return "\n\n".join(lines)


def assumed_numbers(query: str, request: str) -> list[str]:
    """Numbers in the query that are not in my own words: thresholds the model chose."""
    mine = grounding.SourceText(request)
    out = []
    plain = re.sub(r"\b\d+\s?(?:Years?|Yrs?|Y)\b", " ", query, flags=re.I)      # "ROCE 3Years" is a field name, not a threshold
    for n in grounding.numbers(plain):
        if n.value != 0 and not mine.has(n) and n.raw not in out:               # "> 0" only says positive
            out.append(n.raw)
    return out


def _conditions_with(query: str, raws: list[str]) -> list[str]:
    found = []
    for part in re.split(r"\s+(?:AND|OR)\s+", query, flags=re.I):
        clean = part.strip(" ()")
        if any(re.search(rf"(?<![\d.]){re.escape(r)}(?![\d.])", clean) for r in raws) and clean not in found:
            found.append(clean)
    return found


def translate(request: str) -> dict:
    """{ok, query, explanation, assumptions, not_possible, fields_used, attempts, engine}. Never runs the query."""
    request = " ".join(request.split())[:600]
    if len(request) < 4:
        return {"ok": False, "error": "Describe what you are looking for, for example: profitable small caps with low debt and rising margins."}
    eng = llm.engine()
    system = SYSTEM.replace("{fields}", _field_list()).replace("{examples}", _examples())
    user = f"Request: {request}"
    last_error = None
    reply = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        reply = eng.chat(system, user, schema=SCHEMA, max_tokens=400)
        data = llm.parse_json(reply.text) or {}
        query = " ".join(str(data.get("query") or "").split())
        if query:
            check = engine.validate(query)
            if check["ok"]:
                assumed = assumed_numbers(query, request)
                return {
                    "ok": True, "request": request, "query": query, "explanation": str(data.get("explanation") or "").strip(),
                    "assumptions": _conditions_with(query, assumed),
                    "not_possible": [str(x) for x in (data.get("not_possible") or []) if str(x).strip()][:6],
                    "fields_used": check["fields_used"], "attempts": attempt,
                    "engine": {"name": reply.engine, "model": reply.model, "seconds": reply.seconds},
                    "note": "Check the query, then press Run. The AI only wrote the query; the results come from the screener.",
                }
            last_error = check["error"]
            hint = f" Did you mean: {', '.join(last_error['suggestions'][:5])}?" if last_error.get("suggestions") else ""
            user = (f"Request: {request}\n\nYour previous query was:\n{query}\nThe screener rejected it: {last_error['message']}{hint}\n"
                    f"Write a corrected query using only the listed field names.")
        else:
            last_error = {"message": "The model returned no query."}
            user = f"Request: {request}\n\nReturn the JSON object with a non-empty `query`."
    return {"ok": False, "request": request, "attempts": MAX_ATTEMPTS,
            "error": "The AI could not write a valid query for this. Try simpler wording, or build it with the field picker.",
            "last_error": last_error, "engine": {"name": reply.engine, "model": reply.model} if reply else None}
