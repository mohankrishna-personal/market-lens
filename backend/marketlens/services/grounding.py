"""The rule the AI cannot break: a figure is shown only if it is in a cited source.

The model writes statements and names the sources they rest on. This module then checks, in plain
code, every number in every statement against the text of those sources:

* a statement with a figure that is in none of the sources is WITHHELD (never shown);
* a figure found in a source the model forgot to cite gets that citation added;
* a factual statement with no source is moved to "not from your sources";
* a statement whose words barely overlap its sources is flagged "check the source".

So an invented number cannot reach the screen, whatever the model does. Pure functions, unit-tested.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

UNIT_AFTER = re.compile(r"^\s?(%|percent\b|per cent\b|bps\b|basis points?\b|crores?\b|cr\b|lakhs?\b|lacs?\b|millions?\b|mn\b|"
                        r"billions?\b|bn\b|trillions?\b|times\b|x\b|rupees\b|paise\b|days?\b|years?\b|months?\b|quarters?\b)", re.I)
UNIT_BEFORE = re.compile(r"(₹|rs\.?|inr|usd|\$|€|£)\s?$", re.I)
# A digit run glued to letters is a label, not a quantity: 5G, 9M, Q2, FY27, H1, S3, 3QFY26.
_NUM = re.compile(r"(?<![A-Za-z0-9_])(?<!\d[.,])(\d[\d,]*(?:\.\d+)?)")
_CITE = re.compile(r"\[(?:S\d+(?:\s*,\s*(?:S\d+|p\.?\s?\d+))*)\]|\((?:S\d+(?:\s*,\s*S\d+)*)\)|\bS\d+\b")
_FY = re.compile(r"\bF\.?Y\.?\s?'?(\d{4}|\d{2})(?:\s?[-–/]\s?(\d{4}|\d{2}))?\b|\b((?:19|20)\d{2})\s?[-–/]\s?(\d{2})\b", re.I)
STOP = set("the a an and or of in on at to for from by with as is are was were be been it its this that these those which who whom "
           "has have had not no than then also more less over under into about per each their there they we our you your will would "
           "can could may might should company companys year years quarter quarters during while said says according source sources "
           "compared versus vs up down rose fell increased decreased grew declined stood reported".split())


@dataclass
class Number:
    raw: str
    value: Decimal
    decimals: int
    has_unit: bool
    start: int
    end: int

    @property
    def is_year(self) -> bool:
        return self.decimals == 0 and "," not in self.raw and len(self.raw) == 4 and 1990 <= int(self.value) <= 2100 and not self.has_unit


def strip_citations(text: str) -> str:
    return _CITE.sub(lambda m: " " * len(m.group(0)), text)


def numbers(text: str) -> list[Number]:
    """Every quantity written in digits. Labels such as Q2, FY27, 5G or S1 are not quantities."""
    out: list[Number] = []
    for m in _NUM.finditer(text):
        raw = m.group(1).rstrip(",")
        end = m.start(1) + len(raw)
        after = text[end:end + 16]
        before = text[max(0, m.start(1) - 5):m.start(1)]
        if re.match(r"[A-Za-z]", after) and not UNIT_AFTER.match(after):
            continue                                              # 5G, 9MFY26
        try:
            value = Decimal(raw.replace(",", ""))
        except InvalidOperation:
            continue
        decimals = len(raw.split(".")[1]) if "." in raw else 0
        out.append(Number(raw, value, decimals, bool(UNIT_AFTER.match(after) or UNIT_BEFORE.search(before)), m.start(1), end))
    return out


def checkable(text: str) -> list[Number]:
    """The numbers that must be found in a source. A bare single digit ("3 segments") is not checked;
    list markers ("1." at the start of a line) are not quantities."""
    clean = _FY.sub(lambda m: " " * len(m.group(0)), strip_citations(text))     # FY2026-27 is a label, checked apart
    found = []
    for n in numbers(clean):
        if re.fullmatch(r"\s*", clean[:n.start].rsplit("\n", 1)[-1]) and re.match(r"[.)]\s", clean[n.end:n.end + 2]):
            continue
        if n.decimals == 0 and "," not in n.raw and len(n.raw) == 1 and not n.has_unit:
            continue
        found.append(n)
    return found


def fiscal_years(text: str) -> set[int]:
    """Financial years named in a text, as the calendar year they end in: FY27, FY2027, FY2026-27 -> 2027."""
    years: set[int] = set()
    for m in _FY.finditer(text):
        a, b = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        try:
            if b:
                second = int(b)
                second += (int(a) // 100) * 100 if second < 100 and len(a) == 4 else (2000 if second < 100 else 0)
                years.add(second)
            else:
                first = int(a)
                years.add(first + 2000 if first < 100 else first)
        except ValueError:
            continue
    return years


class SourceText:
    """One source's numbers and words, prepared once."""

    def __init__(self, text: str):
        self.text = text
        self.values = [(n.value, n.decimals) for n in numbers(text)]
        self.abs_values = {abs(v) for v, _ in self.values}
        self.fy = fiscal_years(text)
        self.words = {w for w in re.findall(r"[a-z][a-z0-9&\-]{2,}", text.lower())}

    def has(self, n: Number) -> bool:
        """True when the source holds this figure: the same value, or a value that rounds to it at the
        precision the statement used (source 16.636, statement 16.6). Signs are ignored: "fell 5%" may
        quote a source's -5.0."""
        target = abs(n.value)
        if target in self.abs_values:
            return True
        half = Decimal(1).scaleb(-n.decimals) / 2
        for v, d in self.values:
            if d > n.decimals and abs(abs(v) - target) <= half:
                return True
        return False


@dataclass
class Checked:
    text: str
    sources: list[str]
    kind: str                       # fact | interpretation
    status: str                     # ok | weak | unsourced | withheld
    reason: str | None = None
    added_sources: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    support: float | None = None
    extra: dict = field(default_factory=dict)


def _content_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9&\-]{3,}", strip_citations(text).lower()) if w not in STOP}


def check_statement(text: str, cited: list[str], kind: str, sources: dict[str, SourceText], allow: str = "") -> Checked:
    """Check one statement. `allow` is text whose numbers the user supplied themselves (the question)."""
    valid = [s for s in dict.fromkeys(cited) if s in sources]
    allowed = SourceText(allow) if allow else None
    added: list[str] = []
    missing: list[str] = []
    for n in checkable(text):
        if any(sources[s].has(n) for s in valid) or any(sources[s].has(n) for s in added):
            continue
        other = next((sid for sid, src in sources.items() if sid not in valid and src.has(n)), None)
        if other:
            added.append(other)
        elif allowed is not None and allowed.has(n):
            continue
        else:
            missing.append(n.raw)
    cited_now = valid + added
    for fy in fiscal_years(strip_citations(text)):
        pool = cited_now or list(sources)
        named = any(fy in sources[s].fy or str(fy) in sources[s].text for s in pool)
        if not named and not (allowed is not None and (fy in allowed.fy or str(fy) in allowed.text)):
            missing.append(f"FY{fy % 100:02d}")
    kind = kind if kind in ("fact", "interpretation") else "fact"
    if missing:
        shown = ", ".join(dict.fromkeys(missing))
        return Checked(text, cited_now, kind, "withheld", f"It contained {'a figure' if len(set(missing)) == 1 else 'figures'} "
                       f"not found in the sources: {shown}.", added, list(dict.fromkeys(missing)))
    if not cited_now:
        return Checked(text, [], kind, "unsourced", "The model gave no source for this.", [], [])
    words = _content_words(text)
    pool_words: set[str] = set().union(*(sources[s].words for s in cited_now))
    support = (len({w for w in words if w in pool_words or w.rstrip("s") in pool_words}) / len(words)) if words else 1.0
    status = "ok"
    reason = None
    if kind == "fact" and len(words) >= 4 and support < 0.4:
        status, reason = "weak", "Few of this statement's words appear in the cited source: open the source and check it."
    return Checked(text, cited_now, kind, status, reason, added, [], round(support, 2))


def check_all(statements: list[dict], source_texts: dict[str, str], allow: str = "") -> list[Checked]:
    prepared = {sid: SourceText(t) for sid, t in source_texts.items()}
    out = []
    for st in statements:
        text = str(st.get("text") or "").strip()
        if not text:
            continue
        cited = [str(s).strip().strip("[]") for s in (st.get("sources") or []) if isinstance(s, str | int)]
        cited += re.findall(r"S\d+", text)                       # ids the model wrote inline count as citations
        c = check_statement(text, cited, str(st.get("type") or "fact"), prepared, allow)
        c.extra = {k: v for k, v in st.items() if k not in ("text", "sources", "type")}
        out.append(c)
    return out


def _squash(text: str) -> str:
    t = text.lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", re.sub(r"[\"'`]", "", t)).strip(" .,;:")


def quote_found(quote: str, page_text: str) -> bool:
    """Is this quotation really on the page? Exact after normalising spaces and quote marks; or, for a
    quote the model shortened with an ellipsis, each part in order."""
    q, page = _squash(quote), _squash(page_text)
    if len(q) < 12:
        return False
    if q in page:
        return True
    parts = [p.strip(" .,;:") for p in re.split(r"\.\.\.|…", q) if len(p.strip(" .,;:")) >= 6]
    if len(parts) >= 2 and sum(len(p) for p in parts) >= 20:
        pos = 0
        for part in parts:
            pos = page.find(part, pos)
            if pos < 0:
                return False
            pos += len(part)
        return True
    return False


def numbers_supported(text: str, evidence: str) -> list[str]:
    """Figures in `text` that are not in `evidence` (empty list = all supported)."""
    src = SourceText(evidence)
    return [n.raw for n in checkable(text) if not src.has(n)]
