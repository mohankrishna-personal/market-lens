"""Management guidance: finding forward-looking sentences, reading their figures and dates, and comparing quarters.

Pure functions. Nothing here guesses: a figure or period that cannot be read is None, and two statements are compared only
when they are about the same thing, in the same unit and (where a period is given) for the same period.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date

MEASURES: dict[str, str] = {
    "revenue": "Revenue", "revenue_growth": "Revenue growth", "gross_margin": "Gross margin", "ebitda_margin": "EBITDA margin",
    "pat_margin": "PAT margin", "margin": "Margin (kind not said)", "net_profit": "Net profit", "profit_growth": "Profit growth", "capex": "Capex", "debt": "Debt", "tax_rate": "Tax rate", "asset_turnover": "Asset turnover",
    "return_on_capital": "Return on capital", "share_of_revenue": "Share of revenue", "capacity": "Capacity",
    "start_date": "Start or completion date", "order_book": "Order book", "volume": "Volume", "other": "Other",
}
UNITS: dict[str, set[str]] = {               # what a figure for each measure may be stated in
    "revenue": {"INR_CR", "USD_MN"}, "revenue_growth": {"pct"}, "gross_margin": {"pct", "bps"}, "ebitda_margin": {"pct", "bps"},
    "pat_margin": {"pct", "bps"}, "margin": {"pct", "bps"}, "profit_growth": {"pct"},
    "net_profit": {"INR_CR", "USD_MN"}, "capex": {"INR_CR", "USD_MN"}, "debt": {"INR_CR", "USD_MN", "x"}, "tax_rate": {"pct"},
    "asset_turnover": {"x"}, "return_on_capital": {"pct"}, "share_of_revenue": {"pct"}, "capacity": {"KL", "MT", "units"},
    "order_book": {"INR_CR", "USD_MN"},
}
# A target for these stands until it is changed, so two calls can be compared even when one did not name a year.
STANDING = {"gross_margin", "ebitda_margin", "pat_margin", "margin", "tax_rate", "asset_turnover", "return_on_capital", "share_of_revenue", "capacity"}
# The three rows of the many-company grid, and the measures each one gathers, the most telling first.
GRID = {"sales": ("revenue_growth", "revenue"), "margin": ("ebitda_margin", "margin", "gross_margin", "pat_margin"), "profit": ("profit_growth", "net_profit")}
MARGINS = {"ebitda_margin", "gross_margin", "pat_margin", "margin"}
RATES = {"revenue_growth", "profit_growth", *MARGINS}
SAME = 0.01                                   # figures within 1% of each other are the same guidance

CUE = re.compile(
    r"\b(will|we'll|won't|would (?:be|maintain|like|look|continue|remain|stick|grow|expect|target)|expect\w*|target\w*|guid(?:e|ed|ance|ing)|outlook|going forward|plan(?:s|ned|ning)?|aim\w*|on track|should|may|might|"
    r"confident|comfortable|commit\w*|scheduled|anticipat\w*|look(?:ing)? forward|inch towards|by the end|by end|"
    r"by (?:fy|cy|20|mid|march|june|september|december)|next (?:year|quarter|few|two|three|\d)|years? to come|coming (?:year|quarter)s?)", re.I)
TOPIC = re.compile(r"\b(growth|grow|revenues?|sales|margins?|ebitda|capex|debt|roce|profits?|asset turn\w*|order book)\b", re.I)
STRONG = re.compile(r"\b(expect\w*|target\w*|guid(?:e|ed|ance|ing)|confident|will (?:continue to )?(?:grow|improve|increase|be|remain|maintain))\b", re.I)
NOT_COMMITTED = re.compile(r"\b(?:not|n't) (?:\w+ ){0,2}?(?:saying|commit\w*|expect\w*|anticipat\w*|giv\w*|guid\w*|promis\w*)|"
                           r"\bwill take (?:some |a little |more )?time\b", re.I)
LONG_AGO = re.compile(r"\b(?:quarters?|years?) (?:earlier|ago|back|before)\b", re.I)
RESTATED = re.compile(r"\b(?:we|i) (?:have |had |already |clearly )*(?:said|guided|indicated|mentioned|committed|maintained|changed our guidance)\b|\bguidance\b", re.I)
FIRM = re.compile(r"\b(?:will|would|we'll|expect\w*|target\w*|guid\w*|plan\w*|aim\w*|confident|comfortable|commit\w*|scheduled|anticipat\w*|"
                  r"maintain\w*|definitely|sure|on track|outlook)\b", re.I)          # "one program may give $50 million" has none of these
ADDED = re.compile(r"\b(?:another|additional|incremental|further|add)\b", re.I)            # "another 600,000 litres" is not the plant's size
DIRECTION = re.compile(r"grow|improv|increas|decreas|higher|lower|similar|same|maintain|go(?:ing)? up|come down|reduc|soften|better|expand|meaningful|good|"
                       r"healthy|strong|majority|flat|stable|consistent|n't expect|not expect", re.I)
# Talk of what an acquisition or a licensing deal should earn is not the company's own margin.
_DEALS = re.compile(r"\b(?:deals?|acquisitions?|acquire\w*|m&a|in-?licens\w+)\b", re.I)
_PARTS = re.compile(r"\b(?:domestic|india business|india growth|europe\w*|canad\w*|international|exports?|us business|u\.s\.|segments?|divisions?|verticals?)\b", re.I)
_WHOLE = re.compile(r"\b(?:compan(?:y|y's)|consolidated|group|top ?line|revenues?|we as a)\b", re.I)
RECALLED = re.compile(r"\bin the past\b|\b(?:historically|previously|earlier)\b", re.I)
_QUARTER = re.compile(r"\b(?:this|the|next|coming|current)\s+quarter\b|\bq[1-4]\b", re.I)
LOOSE = re.compile(r"\b(?:may|might|could|can)\b", re.I)
_DONE = re.compile(r"\b(?:already (?:at|around|about)|deliver(?:ed|ing)|posted|registered|surpass\w+|achieving|rose|expanded|grown|(?:de|in)creased|stands? at|reached|stood|recorded|reported|achieved|clocked|was|were|grew|came in|invested|spent)\b", re.I)
# Growth put into words, as managements usually do. Read as the usual spans, and always treated as approximate.
_WORDED = re.compile(r"\b(?:(low|mid|high)(?:er|dle)?[\s-]*(?:to|-|–)[\s-]*)?(?:(low|mid|high|early|late)(?:er|dle)?[\s-]*)?(?:(single|double)[\s-]*digits?|teens?)\b", re.I)
_SPANS = {("low", "teen"): (11, 13), ("early", "teen"): (11, 13), ("mid", "teen"): (14, 16), ("high", "teen"): (17, 19), ("late", "teen"): (17, 19),
          (None, "teen"): (11, 19), ("low", "single"): (1, 3), ("mid", "single"): (4, 6), ("high", "single"): (7, 9), (None, "single"): (1, 9),
          ("low", "double"): (10, 13), ("mid", "double"): (14, 16), ("high", "double"): (17, 19)}
_LABEL = re.compile(r"^[A-Z][\w.'\- ]{2,40}:\s+")


def sentences(text: str) -> list[str]:
    flat = " ".join(_LABEL.sub("", " ".join(text.split())).replace("’", "'").replace("‘", "'").split())
    return [s.strip() for s in re.split(r"(?<=[.?!])\s+(?=[A-Z\"“'])", flat) if s.strip()]


def forward_looking(text: str) -> list[tuple[str, str, str]]:
    """(sentence, the one before it, the one after it) for each sentence that looks ahead and states a figure, a date or a financial measure."""
    out = []
    all_ = sentences(text)
    for i, s in enumerate(all_):
        before = all_[i - 1] if i else ""
        if s.endswith("?") or len(s) < 20:
            continue
        ahead = bool(CUE.search(s))
        worded = bool(_WORDED.search(s))
        against = re.search(r"\d", s) and re.search(r"\b(?:for|by) the (?:full )?year\b", s, re.I) and TOPIC.search(s)    # "32% so far against the 35-40% for the year"
        if against or ((re.search(r"\d", s) or worded) and (ahead or CUE.search(before))) or (worded and re.search(r"\b(?:going forward|strategy|guid)", s, re.I)) or (STRONG.search(s) and TOPIC.search(s)):
            out.append((s, before, all_[i + 1] if i + 1 < len(all_) else ""))
    return out


# Words that must be present before a sentence may be filed under a measure: a cost of "10% to 20%" is not revenue growth.
# The first set must be in the sentence itself; the second may also be in the question it answers ("And overall capex?").
IN_SENTENCE = {
    "revenue_growth": r"grow|increase|higher|double|revenue|sales|ramp", "profit_growth": r"grow|increase|higher|double",
    "volume": r"volume|tonn|units|lit(?:er|re)|tablet|reactor",
    "start_date": r"ready|handy|available|operational|start|commenc|complet|commission|launch|online|come|coming|qualif|validat|begin|finish|suppl|revenue|good track",
    "share_of_revenue": r"revenue|sales|share|contribut|turnover|business|mix|segment|portion",
}
IN_CONTEXT = {
    "capex": r"cap ?ex|capital|invest|spend", "debt": r"debt|borrow|leverage", "tax_rate": r"\btax", "asset_turnover": r"asset turn|turnover|asset",
    "return_on_capital": r"roce|return on|\broe\b|\broic\b", "order_book": r"order|backlog|pipeline", "revenue": r"revenue|sales|turnover|top ?line|business",
    "net_profit": r"profit|\bpat\b|earnings|bottom ?line", "profit_growth": r"profit|\bpat\b|earnings|bottom ?line",
}


def fits(measure: str, sentence: str, context: str = "") -> bool:
    own, wide = IN_SENTENCE.get(measure), IN_CONTEXT.get(measure)
    return (not own or bool(re.search(own, sentence, re.I))) and (not wide or bool(re.search(wide, f"{context} {sentence}", re.I)))


def margin_kind(labelled: str, sentence: str, question: str) -> str | None:
    """Which margin: as named in the sentence, else in the question it answers, else "margin" (they did not say). None when neither is about one."""
    kinds = {"gross_margin": r"\bgross\b|\bgcs?\b", "ebitda_margin": r"ebitda|operating margin", "pat_margin": r"\bpat margin|net (?:profit )?margin"}
    asked = question[-320:]
    if not re.search(r"margin|ebitda|\bgross\b|\bgcs?\b", sentence, re.I) and not re.search(r"margin|ebitda", question[-150:], re.I):
        return None                                                                 # neither the answer nor the end of the question is about a margin
    for text in (sentence, asked):
        named = [k for k, w in kinds.items() if re.search(w, text, re.I)]
        if len(named) == 1:
            return named[0]
        if len(named) > 1:
            return labelled if labelled in named else named[0]
    return "margin"


def growth_kind(sentence: str, value: str, question: str) -> str:
    """Growth of what: as named beside the figure, else in the question. "Growth" with nothing named means revenue on these calls."""
    profit, sales = re.compile(r"\bpat\b|profit|earnings|bottom ?line", re.I), re.compile(r"revenue|sales|top ?line|turnover", re.I)
    parts = re.split(r",\s+(?:and|but|while)\s+|;\s+", sentence)
    beside = next((p for p in parts if value and value.lower() in p.lower()), sentence)
    for text in (beside, question[-200:]):
        if profit.search(text) and not sales.search(text):
            return "profit_growth"
        if sales.search(text):
            return "revenue_growth"
    return "revenue_growth"


def refile(unit: str, context: str) -> str | None:
    """The one measure this figure can belong to, judged by its unit and the words around it; None when there is no single answer."""
    found = [m for m in ("capex", "debt", "net_profit", "revenue", "order_book") if unit in UNITS[m] and re.search(IN_CONTEXT[m].replace("|business", ""), context, re.I)]
    return found[0] if len(found) == 1 else None


_OF_SALES = re.compile(r"%\s+of\s+(?:our |the )?(?:overall |total |entire |company )?(?:sales|revenues?|turnover)\b", re.I)
_MOVE = r"(increas|rais|upgrad|cut|reduc|lower)\w*"
_SAID = re.compile(r"\b(?:we|we're|we've|i|to)\b[^.?]*?\b" + _MOVE + r"\s+(?:up\s+)?(?:our|the)?\s*(?:[\w'’]+\s+){0,7}?(?:guidance|outlook)\b|"
                   r"\b(?:are|we're|am)\s+" + _MOVE + r"\s+(?:our|the)?\s*(?:\w+\s+){0,2}?(?:capex|capital expenditure)\b", re.I)


def about_something_else(measure: str, sentence: str, value: str, question: str) -> bool:
    """A rate that belongs to a deal, or to the one business the analyst asked about, though it was not said outright."""
    if measure not in RATES or not value:
        return False
    at = sentence.lower().find(value.lower())
    if at >= 0 and _DEALS.search(sentence[max(0, at - 130):at]):
        return True
    asked = question[-320:]
    parts = list(_PARTS.finditer(asked))
    return measure.endswith("growth") and bool(parts) and not _WHOLE.search(asked[parts[-1].end():]) and not _WHOLE.search(sentence)


def anchor(value: str, sentence: str) -> str:
    """The words of the sentence that hold this figure, for a label that is right but not letter for letter
    ("300 to 400 basis points" where the transcript has "300 to 400 basis point improvement"). Empty when the figures are not there together."""
    nums = re.findall(r"\d[\d,]*(?:\.\d+)?", value)
    if not nums or len(nums) > 2:
        return ""
    lead = r"(?:\b(?:about|around|over|at least|roughly|more than|up to|close to|closer to|nearly|exceed)\s+(?:that |the |a |an )?)?"
    m = re.search(lead + r"(?<![\d.,])" + r"(?!\d).{0,12}?(?<![\d.,])".join(re.escape(n) for n in nums) + r"(?![\d])\s*(?:-?\s*plus|\+)?\s*-?\s*" + _UNIT, sentence, re.I)
    return m.group(0).strip() if m else ""


def against_target(sentence: str) -> str:
    """The target in "32% so far against the 35-40% for the year": what was achieved comes first, and is not it."""
    m = _AGAINST.search(sentence)
    return m.group(1).strip() if m else ""


def with_end(value: str, sentence: str) -> str:
    """"75 to 100 basis points" with the words that point to one end of it ("at the upper end of our guidance range of ...")."""
    m = re.search(r"\b(?:upper|higher|top|lower|bottom) (?:end|half|side)\b[^.;]{0,45}?" + re.escape(value), sentence, re.I) if value else None
    if m:
        return m.group(0)
    more = re.search(re.escape(value) + r"\s*-?\s*plus\b", sentence, re.I) if value else None                 # "a 60% plus gross margin"
    return more.group(0) if more else value


def is_share_of_sales(sentence: str) -> bool:
    return bool(_OF_SALES.search(sentence))


def said_change(sentence: str, context: str = "") -> tuple[str, str] | None:
    """(measure, raised|lowered) when management says outright that it is changing its guidance; None when it does not, or not for what."""
    m = _SAID.search(sentence)
    if not m or NOT_COMMITTED.search(sentence):
        return None
    verb = (m.group(1) or m.group(2)).lower()
    words = {"capex": r"cap ?ex|capital expenditure", "gross_margin": r"gross margin", "ebitda_margin": r"ebitda", "revenue": r"revenue|sales"}
    found = [k for k, w in words.items() if re.search(w, sentence, re.I)] or [k for k, w in words.items() if re.search(w, context, re.I)]
    return (found[0], "raised" if verb in ("increas", "rais", "upgrad") else "lowered") if len(found) == 1 else None


def held_back(sentence: str, value: str) -> bool:
    """Management declined to commit to THIS figure ("I'm not saying we will reach a 1.4x"), not to another one in the sentence."""
    parts = re.split(r"\bbut\b|,\s+(?:and|we|so)\b", sentence)
    part = next((p for p in parts if value and value.lower() in p.lower()), sentence)
    return bool(NOT_COMMITTED.search(part))


def milestone(sentence: str) -> str:
    """Which step a date is for: a plant ready is not the same as its first commercial supplies."""
    if re.search(r"commercial suppl|revenue|good track|shipment", sentence, re.I):
        return "supplies"
    if re.search(r"validat|qualif|trial", sentence, re.I):
        return "validation"
    return "ready"


_PCT = r"((?:over |around |about |at least |above |more than )?\d[\d.]*(?:\s?-?\s?plus)?\s?(?:%|per ?cent(?:age)?|percentage))"
_GROSS, _EBITDA = r"gross margins?", r"ebitda(?: margins?)?"


def margins(sentence: str) -> dict[str, str]:
    """Gross and EBITDA margins stated in one breath ("over 60% gross margin and over 30% EBITDA"): {measure: words}."""
    out = {}
    for key, name in (("gross_margin", _GROSS), ("ebitda_margin", _EBITDA)):
        m = re.search(_PCT + r"\s*(?:of\s+)?" + name, sentence, re.I) or re.search(name + r"\s+(?:of |at |to |is |will be )*" + _PCT, sentence, re.I)
        if m:
            out[key] = m.group(1).strip()
    return out


def already_done(sentence: str, value: str) -> bool:
    """The figure reports a result, not a target ("We delivered 20.4% revenue growth", "has now reached over 9,000 KL, and we will expand").
    When the same figure is given twice ("grew 40% last year, and we look for 40% again"), one live mention is enough to keep it."""
    if not value or not _DONE.search(sentence):
        return False
    if not CUE.search(sentence):
        return not re.search(r"\bable to\b", sentence, re.I)
    spots = [m.start() for m in re.finditer(re.escape(value), sentence, re.I)]
    if not spots:
        return False
    for at in spots:
        before = re.split(r",\s+(?:and|but|which|while|so)\s+|;\s+", sentence[:at])[-1]
        cues = list(CUE.finditer(before))
        # "confident of achieving 35%" looks ahead; "surpassing $1 billion and achieving 16.6%" does not.
        verbs = [v for v in _DONE.finditer(before) if not (v.group(0).lower().endswith("ing") and cues and cues[0].start() < v.start())]
        reported = verbs and (not cues or verbs[-1].start() > cues[-1].start()) and not re.search(r"\bable to\b", before, re.I)
        if not reported:
            return False
    return True


# ----------------------------------------------------------------------------- figures

@dataclass(frozen=True)
class Figure:
    low: float
    high: float
    unit: str
    bound: str | None = None                  # "min" (at least, over), "max" (up to), or None
    approx: bool = False                      # put into words ("mid-teens"), so the span is the usual reading of them
    end: str | None = None                    # "upper" or "lower": the end of the range they now point to

    @property
    def mid(self) -> float:
        return (self.low + self.high) / 2

    def as_dict(self) -> dict:
        return asdict(self)


_N = r"(\d[\d,]*(?:\.\d+)?)"
_UNIT = (r"(%|bps\b|basis points?|per ?cent(?:age)?|percentage|crores?|crs?\b|lakhs?|million|mn\b|billion|bn\b|kilo ?lit(?:er|re)s?|kls?\b|cubic met(?:er|re)s?|lit(?:er|re)s?|"
         r"tonn?es?|mt\b|x\b|times)")
_AGAINST = re.compile(r"\b(?:so far|till now|to date|until now)\b.{0,25}?\bagainst\b\s*(?:the |our |a |an )?(?:guidance of |target of |guided )?(.{1,30}?" + _UNIT + ")", re.I)
_MIN = re.compile(r"\b(over|more than|at least|above|minimum|upwards? of|north of|in excess of|exceed\w*|higher than|greater than|or more|and above)\b|>|\d\s*%?\s*-?\s*plus\b|\d\s*\+", re.I)
_MAX = re.compile(r"\b(up to|below|less than|at most|not more than|maximum|under)\b", re.I)


def _unit(word: str, dollars: bool, rupees: bool = True) -> tuple[str, float] | None:
    w = word.lower().replace(" ", "")
    if w.startswith(("%", "percent")):
        return "pct", 1.0
    if w in ("bps", "basispoint", "basispoints"):
        return "bps", 1.0
    if w.startswith("cr"):
        return "INR_CR", 1.0
    if w.startswith("lakh"):
        return "INR_CR", 0.01
    if w in ("million", "mn", "billion", "bn") and not (dollars or rupees):
        return None                                                                 # "2 million" of what? Litres, tablets: not guessed
    if w in ("million", "mn"):
        return ("USD_MN", 1.0) if dollars else ("INR_CR", 0.1)
    if w in ("billion", "bn"):
        return ("USD_MN", 1000.0) if dollars else ("INR_CR", 100.0)
    if w.startswith(("kilol", "kl", "cubic")):
        return "KL", 1.0
    if w.startswith("lit"):
        return "KL", 0.001
    if w.startswith(("ton", "mt")):
        return "MT", 1.0
    return "x", 1.0


def figure(text: str) -> Figure | None:
    """The one figure, or range, in a phrase, with the end of the range management points to ("the upper end of 75 to 100 bps")."""
    f = _figure(text)
    m = re.search(r"\b(upper|higher|top|lower|bottom) (?:end|half|side)\b", text or "", re.I)
    if f and m and f.high > f.low:
        up, mid = m.group(1).lower() in ("upper", "higher", "top"), f.mid
        return Figure(mid if up else f.low, f.high if up else mid, f.unit, f.bound, f.approx, "upper" if up else "lower")
    return f


def worded(text: str) -> Figure | None:
    """"low to mid-teens" -> about 11-16%; "double digits" -> 10% or more; "high single digit" -> about 7-9%."""
    m = _WORDED.search(text or "")
    if not m:
        return None
    first, second, digits = ((g or "").lower() or None for g in m.groups())
    kind = digits or "teen"
    if kind == "double" and not first and not second:
        return Figure(10, 10, "pct", "min", True)
    if kind == "single" and re.search(r"high[\s-]*single[\s-]*digits?.{0,12}low[\s-]*double", text, re.I):
        return Figure(7, 13, "pct", None, True)
    lo, hi = _SPANS.get((first or second, kind), (None, None)), _SPANS.get((second or first, kind), (None, None))
    if lo[0] is None or hi[1] is None:
        return None
    return Figure(lo[0], hi[1], "pct", "min" if _MIN.search(text) else None, True)


def _figure(text: str) -> Figure | None:
    """The one figure, or range, in a short phrase such as "around INR3,000 crores", "25% to 26%" or "60-plus percentage"."""
    t = " ".join((text or "").replace("₹", "INR ").split())
    dollars = bool(re.search(r"\$|usd|dollar", t, re.I))
    rupees = bool(re.search(r"inr|\brs\b|rupee", t, re.I))
    num = lambda s: float(s.replace(",", ""))                                       # noqa: E731
    m = re.search(_N + r"\s*(?:-?\s*plus|\+)?\s*-?\s*" + _UNIT + r"?\s*(?:to|-|–|and)\s*(?:INR|Rs\.?|USD|\$)?\s*" + _N + r"\s*" + _UNIT, t, re.I)
    if m:
        u = _unit(m.group(4), dollars, rupees)
        a, b = num(m.group(1)), num(m.group(3))
        if u and a <= b:
            return Figure(a * u[1], b * u[1], u[0])
    m = re.search(_N + r"\s*(?:plus or minus|plus/minus|\+/-|give or take)\s*(?:INR|Rs\.?)?\s*" + _N + r"\s*" + _UNIT, t, re.I)
    if m:                                                                           # "2,500 plus or minus 200 crores"
        u = _unit(m.group(3), dollars, rupees)
        if u:
            return Figure((num(m.group(1)) - num(m.group(2))) * u[1], (num(m.group(1)) + num(m.group(2))) * u[1], u[0])
    m = re.search(_N + r"\s*(?:-?\s*plus\b|\+)?\s*-?\s*" + _UNIT, t, re.I)
    if not m:
        return worded(t)
    u = _unit(m.group(2), dollars, rupees)
    if u is None:
        return None
    v = num(m.group(1)) * u[1]
    swing = re.search(r"(?:plus or minus|plus/minus|\+/-|give or take)\s*(?:INR|Rs\.?)?\s*" + _N, t, re.I)
    if swing:
        d = num(swing.group(1)) * u[1]
        return Figure(v - d, v + d, u[0])
    return Figure(v, v, u[0], "min" if _MIN.search(t) else "max" if _MAX.search(t) else None)


# ----------------------------------------------------------------------------- periods and dates

MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def fiscal_year_of(d: date) -> int:
    return d.year + (d.month >= 4)


def _year(s: str) -> int:
    return int(s) if len(s) == 4 else 2000 + int(s)


def period(text: str, call: date) -> str | None:
    """The fiscal period a target is for ("FY27", "FY27-FY28", "FY30"), read from the words and the date of the call; else None."""
    t = " ".join((text or "").lower().replace("’", "'").split())
    if not t:
        return None
    if re.search(r"\bq[1-4]|\bh[12]\b|quarter|half|part of", t):
        return None                                                                 # a part-year: shown as said, never compared as a year
    years = [_year(a or b) for a, b in re.findall(r"\bfy\s?'?\s?(20\d\d|\d\d)\b|'(\d\d)\b", t)]
    if not years:
        years = [int(y) for y in re.findall(r"\b(20[2-4]\d)\b", t) if "calendar" not in t and not re.search(r"\bcy\b|mid|end", t)]
    now = fiscal_year_of(call)
    if years:
        lo, hi = min(years), max(years)
        return f"FY{lo % 100:02d}" if lo == hi else f"FY{lo % 100:02d}-FY{hi % 100:02d}"
    m = re.search(r"(?:next|coming)\s+(\d|two|three|four|five)\s+(?:financial |fiscal )?years?|(\d|two|three|four|five) years'? time", t)
    if not m and re.search(r"\b(?:end|mid|early|beginning)\b", t):
        return None                                                                 # a point in time ("end of this year"), not a year
    early = call.month in (4, 5)                                                    # a year-end call: "this/next year" can mean either
    if m:
        n = {"two": 2, "three": 3, "four": 4, "five": 5}.get(m.group(1) or m.group(2)) or int(m.group(1) or m.group(2))
        first = now if early else now + 1
        return f"FY{first % 100:02d}-FY{(first + n - 1) % 100:02d}" if n > 1 else f"FY{first % 100:02d}"
    if early:
        return None
    if re.search(r"\b(this|current|full|rest of the|for the)\s+(?:financial |fiscal |full )?year", t):
        return f"FY{now % 100:02d}"
    if re.search(r"\bnext\s+(?:financial |fiscal )?year", t):
        return f"FY{(now + 1) % 100:02d}"
    return None


_YEARS = r"(?:\d|two|three|four|five)"
_LONG = re.compile(r"\b" + _YEARS + r"\s*(?:-|–|to)\s*" + _YEARS + r"[\s-]*years?|\bcagr\b|compounded|\b(?:3|4|5|three|four|five)[\s-]*years?\b|(?:long|medium|mid)[\s-]*term|"
                   r"\baspir", re.I)


def horizon(said: str, sentence: str, call: date) -> str:
    """"near": this year, or no year named. "next": the year after. "long": several years, a CAGR or an aspiration. "quarter": one quarter.
    Growth of 30-35% next year does not lower 35-40% for this one, so different lengths and years ahead are told apart."""
    p = period(said, call)
    if not p and re.search(r"next (?:financial |fiscal )?year", f"{said} {sentence}", re.I) and _QUARTER.search(f"{said} {sentence}"):
        return "near"                                                               # "for the coming quarter and also next financial year"
    if not p and _QUARTER.search(f"{said} {sentence}"):
        return "quarter"
    if p:
        last = int(p[-2:])
        ahead = last - fiscal_year_of(call) % 100
        return "long" if ahead > 1 or "-" in p else "next" if ahead == 1 else "near"
    return "long" if _LONG.search(f"{said} {sentence}") else "near"


def stated_year(sentence: str) -> str:
    """The year named in the sentence itself, for when it was not picked out ("revenue growth in FY27", "for the year")."""
    m = re.search(r"\bFY\s?'?\s?(?:20)?\d\d\b|\b(?:for the|this|the full|next) (?:full |financial |fiscal )?year\b", sentence, re.I)
    return m.group(0) if m else ""


Window = tuple[date, date]


def when(text: str, call: date) -> Window | None:
    """The span of days a stated date can mean. Loose words give a wide span: "end of this year" may be December or March."""
    t = " ".join((text or "").lower().replace("’", "'").split())
    now_fy = fiscal_year_of(call)
    span = lambda y1, m1, y2, m2: (date(y1, m1, 1), date(y2, m2, 28))               # noqa: E731
    m = re.search(r"\b(?:q|quarter )([1-4])\s*(?:of |in )?\s*(?:fy\s?'?|')(20\d\d|\d\d)\b", t)
    m2 = re.search(r"\b(?:q|quarter )([1-4])\s*(?:of |in )?\s*(?:the )?(this|current|next)\s+(?:financial |fiscal )?year", t)
    if m or m2:
        q = int((m or m2).group(1))                                                 # type: ignore[union-attr]
        fy = _year(m.group(2)) if m else now_fy + (m2.group(2) == "next")           # type: ignore[union-attr]
        y, first = (fy, 1) if q == 4 else (fy - 1, 4 + 3 * (q - 1))
        return span(y, first, y, first + 2)
    m = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*,?\s*'?(20\d\d|\d\d)\b", t)
    if m:
        return span(_year(m.group(2)), MONTHS[m.group(1)], _year(m.group(2)), MONTHS[m.group(1)])
    if re.search(r"\b(this|current) quarter", t):
        first = 3 * ((call.month - 1) // 3) + 1
        return span(call.year, first, call.year, first + 2)
    m = re.search(r"\bfy\s?'?\s?(20\d\d|\d\d)\b", t)
    m2 = re.search(r"\b(this|current|next)\s+(?:financial|fiscal)\s+year", t)
    if m or m2:
        fy = _year(m.group(1)) if m else now_fy + (m2.group(1) == "next")           # type: ignore[union-attr]
        return span(fy - 1, 4, fy, 3)
    m = re.search(r"\b(20[2-4]\d)\b", t) or re.search(r"\bcy\s?'?(\d\d)\b|'(\d\d)\b", t)
    rel = None
    if m:
        rel = _year(next(g for g in m.groups() if g))
    elif re.search(r"next (?:calendar )?year", t):
        rel = call.year + 1
    elif re.search(r"(?:this|current) (?:calendar )?year", t):
        rel = call.year
    if rel is None:
        return None
    if "mid" in t:
        return span(rel, 5, rel, 8)
    if re.search(r"second half|\bh2\b", t):
        return span(rel, 7, rel, 12)
    if re.search(r"first half|\bh1\b", t):
        return span(rel, 1, rel, 6)
    if re.search(r"early|beginning|start of", t):
        return span(rel, 1, rel, 4)
    if re.search(r"\bend\b", t):
        loose = not m and "calendar" not in t                                       # "end of this year": calendar or financial year
        return span(rel, 10, now_fy, 3) if loose and now_fy > rel else span(rel, 10, rel, 12)
    return span(rel, 1, rel, 12)


# ----------------------------------------------------------------------------- comparing two quarters

NO_DATE, NO_FIGURE = "A date could not be read in one of the calls", "No figure in one of the calls"
NOTHING_TO_COMPARE = (NO_DATE, NO_FIGURE)


def compare(measure: str, old: dict, new: dict) -> dict:
    """{"change": raised|lowered|maintained|later|earlier|None, "why": ...} for two items about the same thing.
    Each item has "figure" (dict or None), "window" (pair of ISO dates or None) and "period" (canonical, or None)."""
    if old.get("not_committed") or new.get("not_committed"):
        return {"change": None, "why": "Management said it was not committing to this figure"}
    if measure == "start_date":
        a, b = old.get("window"), new.get("window")
        if not a or not b:
            return {"change": None, "why": NO_DATE}
        if old.get("milestone") != new.get("milestone"):
            return {"change": None, "why": "The dates are for different steps, such as a plant being ready and its first supplies"}
        if b[0] > a[1]:
            return {"change": "later", "why": None}
        if b[1] < a[0]:
            return {"change": "earlier", "why": None}
        return {"change": "maintained", "why": None}
    fa, fb = old.get("figure"), new.get("figure")
    if not fa or not fb:
        return {"change": None, "why": NO_FIGURE}
    if fa["unit"] != fb["unit"]:
        return {"change": None, "why": "Stated in different units"}
    pa, pb = old.get("period"), new.get("period")
    if pa != pb and not (measure in STANDING and (pa is None or pb is None)):
        return {"change": None, "why": f"For different periods ({pa or 'not stated'}, then {pb or 'not stated'})"}
    if pa is None and pb is None and measure not in STANDING:
        return {"change": None, "why": "The period was not stated, so the figures may not be for the same one"}
    if measure == "capacity" and (old.get("added") or new.get("added")):
        return {"change": None, "why": "One of the figures is an addition, not the size of the plant"}
    change, why = move(fa, fb)
    return {"change": change, "why": why}


RAISED_ABOVE_FLOOR = 1.1
BPS_SLACK = 10.0                              # "70 to 100" and "75 to 100 basis points" are the same guidance


def move(a: dict, b: dict) -> tuple[str | None, str | None]:
    """raised | lowered | maintained for two figures in the same unit, or None with the reason.
    A range moves when one end moves and the other does not go the other way. Growth in words ("mid-teens") moves only when the spans part."""
    lo1, hi1, lo2, hi2 = a["low"], a["high"], b["low"], b["high"]
    slack = BPS_SLACK if b["unit"] == "bps" else 0.0
    near = lambda p, q: abs(p - q) <= max(slack, SAME * max(abs(p), abs(q)))                   # noqa: E731
    floor_note = "One call gave only a floor or a ceiling, which the other figure also meets"
    if near((lo1 + hi1) / 2, (lo2 + hi2) / 2) and (near(lo1, lo2) or a["bound"] or b["bound"]):
        return "maintained", None
    if a.get("approx") or b.get("approx"):
        if lo2 > hi1 or (b["bound"] == "min" and lo2 >= hi1):
            return "raised", None
        if hi2 < lo1 and b["bound"] != "min":
            return "lowered", None
        return "maintained", "Given in words, and the usual spans overlap"
    if b["bound"] == "min":
        if lo2 > hi1:
            return "raised", None
        if a["bound"] is None and lo1 <= lo2 <= hi1 and hi1 > lo1:
            return "maintained", "Now given as a floor inside the earlier range"
        return (None, floor_note) if a["bound"] is None or lo2 > lo1 else ("lowered", None)
    if a["bound"] == "min":
        if hi2 < lo1:
            return "lowered", None
        if b["unit"] in ("pct", "bps") and lo2 > lo1 * RAISED_ABOVE_FLOOR:
            return "raised", "The earlier figure was a floor, and the new one is well above it"
        return None, floor_note
    if a["bound"] == "max" or b["bound"] == "max":
        return ("lowered", None) if hi2 < lo1 else ("raised", None) if lo2 > hi1 else (None, floor_note)
    up_lo, up_hi = not near(lo1, lo2) and lo2 > lo1, not near(hi1, hi2) and hi2 > hi1
    down_lo, down_hi = not near(lo1, lo2) and lo2 < lo1, not near(hi1, hi2) and hi2 < hi1
    if (up_lo or up_hi) and not (down_lo or down_hi):
        if b.get("end") == "upper" and near(hi1, hi2):
            return "raised", "Same range, now its upper end"
        return "raised", None if up_lo and up_hi else "Only the upper end moved" if up_hi else "Only the lower end moved"
    if (down_lo or down_hi) and not (up_lo or up_hi):
        if b.get("end") == "lower" and near(lo1, lo2):
            return "lowered", "Same range, now its lower end"
        return "lowered", None if down_lo and down_hi else "Only the lower end moved" if down_lo else "Only the upper end moved"
    return "maintained", "The range was narrowed or widened around the same middle"


def compare_rate(measure: str, old: dict, new: dict) -> dict:
    """For the many-company grid: a growth rate or a margin is lined up with the last one given even when the year has moved on
    ("35-40% for FY26", then "35-40% for FY27"), and says so. Amounts still need the same year."""
    fa, fb = old.get("figure"), new.get("figure")
    if measure not in RATES:
        return {**compare(measure, old, new), "rolled": False}
    if not fa or not fb or fa["unit"] != fb["unit"]:
        return {"change": None, "why": NO_FIGURE if not fa or not fb else "Stated in different units", "rolled": False}
    same_year = bool(old.get("period") and old["period"] == new.get("period"))       # said in January for next year, and in May for this one
    if old.get("horizon") != new.get("horizon") and not same_year:
        return {"change": None, "why": "They are for different times ahead, such as this year and later years", "rolled": False}
    if fb["unit"] == "bps" and old.get("period") and new.get("period") and old["period"] != new["period"]:
        # +150 bps one year and +100 the next still adds up: a smaller step is not lower guidance.
        return {"change": None, "why": "Each is a change in margin for its own year", "rolled": False}
    change, why = move(fa, fb)
    return {"change": change, "why": why, "rolled": bool(old.get("period") and new.get("period") and old["period"] != new["period"])}


def show(fig: dict | None, value: str) -> str:
    """A figure short enough for a grid cell: "30-35%", ">20%", "~59%", "+75-100 bps", "low to mid-teens", "₹3,000 cr"."""
    if not fig:
        return ""
    if fig.get("approx"):
        m = _WORDED.search(value)
        return re.sub(r"\s+", " ", m.group(0)).lower() if m else ""
    lo, hi = fig["low"], fig["high"]
    if fig.get("end") == "upper":
        lo = 2 * lo - hi
    elif fig.get("end") == "lower":
        hi = 2 * hi - lo
    n = lambda x: f"{x:,.2f}".rstrip("0").rstrip(".")                                # noqa: E731
    span = n(lo) if abs(hi - lo) < 1e-9 else f"{n(lo)}-{n(hi)}"
    unit = fig["unit"]
    text = {"pct": f"{span}%", "bps": f"+{span} bps", "INR_CR": f"₹{span} cr", "USD_MN": f"${span} mn", "x": f"{span}x", "KL": f"{span} KL"}.get(unit, span)
    if fig["bound"] == "min":
        sign = ">" if re.search(r"\b(?:over|more than|exceed\w*|above|north|excess|higher|greater)\b|>", value, re.I) else "≥"
        return sign + text.lstrip("+") if unit != "bps" else f"{text}+"
    if fig["bound"] == "max":
        return "≤" + text
    return ("~" if re.search(r"\b(?:about|around|close|closer|roughly|approximately|near|ballpark|somewhere|odd|ish)\b", value, re.I) and lo == hi else "") + text
