"""Corporate actions: read the exchange's purpose text and derive price-adjustment factors.

Convention: `factor` multiplies every price BEFORE the ex-date (and divides volumes), so a
1:1 bonus or a Rs 10 -> Rs 5 split both have factor 0.5. Dividends, rights, buybacks and
demergers are recorded and shown as chart markers but do not adjust prices (decision 5).
A bonus of debentures or preference shares (`bonus_non_equity`) does not change the equity
share count and never adjusts prices.

`resolve_share_base` turns the stored rows into the factors actually applied (decision 59):
the same action listed more than once counts once, each date is checked against the
unadjusted closes, and a split missing from the exchange's list can be derived from a
face-value change in the exchange's market-cap file.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import combinations


@dataclass
class ParsedAction:
    action_type: str
    ratio_num: float | None = None
    ratio_den: float | None = None
    face_from: float | None = None
    face_to: float | None = None
    dividend_amount: float | None = None
    factor: float | None = None


_NUM = r"(\d+(?:\.\d+)?)"
_CUR = r"(?:RS|RE|INR)"
# "FV SPLT FRM RS 5 TO RE 1", "FVSPLT FRM RS 10 TO RS 2", "FACE VALUE SPLIT ... FROM RS 10/- ... TO RS 2/-",
# "CNSLDATNRE1 TO RS10", "FVSPLTFRM100TO1", "FVSPLTFRM 761.25TO76.125", "BON1:1/FVSPLTFRMRS5TORS2",
# "BONUS1:2/FVSPLIT10TO2"
_FACE_CHANGE = re.compile(
    rf"(?:(?:FRO?M|FR|SPLI?T)\s*{_CUR}?|{_CUR})\.?\s*{_NUM}\s*(?:/-)?\s*(?:PER\s+SHARE\s+)?TO\s*{_CUR}?\.?\s*{_NUM}"
)
# "BONUS 1:1", "BON 1:2/SPLIT ...", "BON1:1/..." (not "BOND"); an ETF's free units: "ADD ISSUANCE 9:1"
_BONUS = re.compile(rf"(?:BON(?:US)?(?!D)|ADD(?:ITIONAL|L)?\.?\s*ISSUANCE)\D{{0,12}}?{_NUM}\s*:\s*{_NUM}")
# "SCH AGMT-BONUS DEBT1:1", "SCH AGMT-BONUS NCRPS 4:1", "BONUS PREF SHARES": bonus debentures or preference shares
_BONUS_NON_EQUITY = re.compile(
    r"BON(?:US)?(?!D)\W*(?:OF\W*)?(?:NCRPS|OCRPS|CRPS|RPS|NCD|DEBT|DEB|DEBENTURE|PREF|PREFERENCE|BOND)")
_RIGHTS = re.compile(rf"RIGHTS?\D{{0,12}}?{_NUM}\s*:\s*{_NUM}")
_DIV_AMOUNT = re.compile(rf"{_CUR}\.?\s*{_NUM}")

SHARE_BASE_TYPES = ("split", "bonus", "consolidation")


def split_factor(face_from: float | None, face_to: float | None) -> float | None:
    """Price multiplier for a face-value split or consolidation (new face / old face)."""
    if face_from is None or face_to is None or face_from <= 0 or face_to <= 0:
        return None
    return face_to / face_from


def bonus_factor(new_shares: float | None, held_shares: float | None) -> float | None:
    """Price multiplier for a bonus of `new_shares` for every `held_shares` held."""
    if new_shares is None or held_shares is None or new_shares <= 0 or held_shares <= 0:
        return None
    return held_shares / (new_shares + held_shares)


def parse_purpose(purpose: str) -> ParsedAction:
    """Classify an NSE corporate-action purpose string and extract its numbers."""
    text = re.sub(r"\s+", " ", (purpose or "").upper()).strip()
    is_split = bool(re.search(r"SPLI?T|SUB-?\s?DIVISION", text))
    is_consol = bool(re.search(r"CONSOL|CNSLD", text))
    bonus = _BONUS.search(text)
    if _BONUS_NON_EQUITY.search(text) and not (is_split or is_consol):
        return ParsedAction("bonus_non_equity", ratio_num=float(bonus.group(1)) if bonus else None,
                            ratio_den=float(bonus.group(2)) if bonus else None)

    if is_split or is_consol:
        m = _FACE_CHANGE.search(text)
        face_from = float(m.group(1)) if m else None
        face_to = float(m.group(2)) if m else None
        factor = split_factor(face_from, face_to) if m else None
        kind = "consolidation" if (factor is not None and factor > 1) or (is_consol and not is_split) else "split"
        action = ParsedAction(kind, face_from=face_from, face_to=face_to, factor=factor)
        if bonus:  # combined filing ("BON 1:2/SPLIT RS10 TO RS5"): apply both
            b = bonus_factor(float(bonus.group(1)), float(bonus.group(2)))
            if b and action.factor:
                action.factor *= b
            action.ratio_num, action.ratio_den = float(bonus.group(1)), float(bonus.group(2))
        return action

    if bonus:
        num, den = float(bonus.group(1)), float(bonus.group(2))
        action = ParsedAction("bonus", ratio_num=num, ratio_den=den, factor=bonus_factor(num, den))
        if "DIV" in text:
            amounts = [float(a) for a in _DIV_AMOUNT.findall(text)]
            action.dividend_amount = sum(amounts) if amounts else None
        return action

    if "DIV" in text and "SUB-DIV" not in text:
        amounts = [float(a) for a in _DIV_AMOUNT.findall(text)]
        return ParsedAction("dividend", dividend_amount=sum(amounts) if amounts else None)

    rights = _RIGHTS.search(text)
    if rights or "RIGHT" in text:
        return ParsedAction("rights", ratio_num=float(rights.group(1)) if rights else None,
                            ratio_den=float(rights.group(2)) if rights else None)
    if "BUY" in text and "BACK" in text:
        return ParsedAction("buyback")
    if "DEMERGER" in text or "DE-MERGER" in text or "SCHEME OF ARR" in text:
        return ParsedAction("demerger")
    return ParsedAction("other")


# ============================================================================ which factors apply, and when

SAME_ACTION_DAYS = 10        # the same action listed again within this many days is the same action
SEARCH_DAYS = 7              # the price change is looked for this many days either side of the listed ex-date
DETECTABLE = math.log(1.25)  # a factor at least this far from 1 must be visible in the closes to be applied
MAX_ERROR = 0.30             # the day's close ratio must be within this (log) distance of the factor ...
HALF_WAY = 0.5               # ... and closer to the factor than to "no change"


@dataclass(frozen=True)
class Component:
    """One share-base change: a face-value change (`fv`, from, to), a bonus (`bonus`, new, held), or a
    stored price factor with no ratio behind it (`factor`, 1, factor)."""
    kind: str
    a: float
    b: float

    @property
    def factor(self) -> float:
        if self.kind == "bonus":
            return self.b / (self.a + self.b)
        return self.b / self.a

    def label(self) -> str:
        if self.kind == "fv":
            return f"face value {_n(self.a)} to {_n(self.b)}"
        if self.kind == "bonus":
            return f"bonus {_n(self.a)}:{_n(self.b)}"
        return f"price factor {self.b:.4g}"


def _n(x: float) -> str:
    return f"{x:g}"


def components(p: ParsedAction | dict) -> list[Component]:
    """The share-base changes a parsed action (or a stored corporate_actions row) contains."""
    g = (lambda k: p.get(k)) if isinstance(p, dict) else (lambda k: getattr(p, k))
    kind, face_from, face_to, num, den = (g(k) for k in ("action_type", "face_from", "face_to", "ratio_num", "ratio_den"))
    out: list[Component] = []
    if kind in ("split", "consolidation") and face_from is not None and face_to is not None \
            and split_factor(face_from, face_to):
        out.append(Component("fv", float(face_from), float(face_to)))
    if kind in SHARE_BASE_TYPES and num is not None and den is not None and bonus_factor(num, den):
        out.append(Component("bonus", float(num), float(den)))
    factor = g("factor")
    if not out and kind in SHARE_BASE_TYPES and factor is not None and factor > 0:
        out.append(Component("factor", 1.0, float(factor)))
    return out


@dataclass
class Decision:
    applied_on: date | None
    note: str


@dataclass
class Resolution:
    decisions: dict = field(default_factory=dict)   # row key -> Decision
    derived: list = field(default_factory=list)     # [{"ex_date", "seen_on", "face_from", "face_to", "factor", "note"}]
    factors: list = field(default_factory=list)     # [(ex_date, factor)] applied


def _move_text(r: float) -> str:
    return f"{(r - 1) * 100:+.0f}%"


def _ratios(closes: list[tuple[date, float]]) -> list[tuple[date, float]]:
    """(session, close / previous close) for every session after the first."""
    out = []
    for (_, c0), (d1, c1) in zip(closes, closes[1:], strict=False):
        if c0 and c1 and c0 > 0 and c1 > 0:
            out.append((d1, c1 / c0))
    return out


def _session_on_or_after(ratios: list[tuple[date, float]], d: date) -> tuple[date, float] | None:
    for s, r in ratios:
        if s >= d:
            return s, r
    return None


def _fits(factor: float, ratio: float) -> float | None:
    """Log distance between a day's close ratio and the factor, when it counts as a match."""
    err = abs(math.log(ratio) - math.log(factor))
    return err if err < min(MAX_ERROR, HALF_WAY * abs(math.log(factor))) else None


def _product(comps) -> float:
    f = 1.0
    for c in comps:
        f *= c.factor
    return f


def _cluster(items: list, key) -> list[list]:
    """Group date-sorted items whose dates lie within SAME_ACTION_DAYS of the previous one."""
    groups: list[list] = []
    for it in sorted(items, key=key):
        if groups and (key(it) - key(groups[-1][-1])).days <= SAME_ACTION_DAYS:
            groups[-1].append(it)
        else:
            groups.append([it])
    return groups


def resolve_share_base(rows: list[dict], closes: list[tuple[date, float]],
                       face_values: list[tuple[date, float]] | None = None,
                       demergers: list[date] | None = None) -> Resolution:
    """Decide which split/bonus/consolidation rows of ONE security adjust prices, and from which session.

    rows: {"key", "ex_date", "components": [Component], "manual_factor": float | None}
    closes: unadjusted (date, close), sorted; face_values: (date, face value) from the market-cap file, sorted;
    demergers: ex-dates of demergers listed for the security.

    - The same change listed more than once within SAME_ACTION_DAYS (a corrected ex-date, or a combined
      "bonus/split" row next to separate rows) is one change, applied once.
    - A change is applied on the session whose close ratio matches it, searched SEARCH_DAYS either side of
      the listed ex-date and on the first session after it (a stock suspended around a consolidation trades
      again weeks later). If several changes were listed together, the largest set that matches is applied.
    - A demerger on the same date also moves the price, so a change listed with one is applied on the listed
      ex-date when that day's move goes the same way and is at least half the factor.
    - A change too small to see in prices (factor within 25% of 1) is applied on the listed ex-date.
    - A visible change with no matching move is not applied (the ex-date did not hold, or the action was
      postponed); one dated after the last close waits for prices.
    - A manual factor is applied on its ex-date as given.
    - A face-value change in the market-cap file with no applied action nearby becomes a derived split or
      consolidation when the closes confirm it.
    """
    res = Resolution()
    ratios = _ratios(closes)
    last_close = closes[-1][0] if closes else None
    applied: dict[date, list[Component]] = {}

    def apply(d: date, comps) -> None:
        applied.setdefault(d, []).extend(comps)

    auto = []
    for row in rows:
        if row.get("manual_factor"):
            res.decisions[row["key"]] = Decision(row["ex_date"], "applied on the ex-date (manual factor)")
            res.factors.append((row["ex_date"], row["manual_factor"]))
        elif row["components"]:
            auto.append(row)
        else:
            res.decisions[row["key"]] = Decision(None, "not applied: the ratio could not be read from the exchange text")

    # a fixed order (date, fuller rows first, text) so repeated rebuilds give the same notes
    auto.sort(key=lambda r: (r["ex_date"], -len(r["components"]), str(r["key"])))
    for group in _cluster(auto, key=lambda r: r["ex_date"]):
        distinct: list[Component] = []
        for row in group:
            for c in row["components"]:
                if c not in distinct:
                    distinct.append(c)
        stated = sorted({r["ex_date"] for r in group})
        lo, hi = stated[0] - timedelta(days=SEARCH_DAYS), stated[-1] + timedelta(days=SEARCH_DAYS)
        window = [(s, r) for s, r in ratios if lo <= s <= hi]
        stated_sessions = {x for x in (_session_on_or_after(ratios, d) for d in stated) if x}
        # outcome per change: (session applied from or None, the note; "{where}" is filled in per listing)
        outcome: dict[Component, tuple[date | None, str]] = {}

        if last_close is not None and stated[0] > last_close:
            for c in distinct:
                outcome[c] = (None, "waiting: the ex-date is after the latest price")
        elif not window:
            for c in distinct:
                outcome[c] = (stated[0], "applied on the listed ex-date (no prices around it to check)")
        else:
            best = None
            for size in range(len(distinct), 0, -1):
                for subset in combinations(distinct, size):
                    f = _product(subset)
                    candidates = sorted(set(window) | stated_sessions) if abs(math.log(f)) >= DETECTABLE \
                        else sorted(stated_sessions)
                    for s, r in candidates:
                        err = _fits(f, r)
                        if err is not None and (best is None or err < best[0] - 1e-9):
                            best = (err, s, r, subset)
            if best:
                _, s, r, subset = best
                for c in subset:
                    outcome[c] = (s, f"applied {{where}}; close moved {_move_text(r)}")
            first = min(stated_sessions)[0] if stated_sessions else stated[0]
            for c in distinct:
                if c in outcome:
                    continue
                rows_c = [r for r in group if c in r["components"]]
                own = [x for x in (_session_on_or_after(ratios, r["ex_date"]) for r in rows_c) if x]
                with_demerger = [(sd, r) for sd, r in own
                                 if any(abs((sd - d).days) <= 3 for d in demergers or [])
                                 and math.log(r) * math.log(c.factor) > 0
                                 and abs(math.log(r)) >= HALF_WAY * abs(math.log(c.factor))]
                if abs(math.log(c.factor)) < DETECTABLE:
                    outcome[c] = (first, "applied {where} (too small to confirm from prices)")
                elif with_demerger:
                    sd, r = with_demerger[0]
                    outcome[c] = (sd, "applied {where}; a demerger the same day also moved the price "
                                      f"(close moved {_move_text(r)}), so the closes cannot confirm the ratio")
                else:
                    outcome[c] = (None, f"not applied: no close within {SEARCH_DAYS} days of the ex-date moved "
                                        f"by the factor {c.factor:.4g}")
        for c, (d, _) in outcome.items():
            if d is not None:
                apply(d, [c])

        def own_session(row: dict) -> date:
            hit = _session_on_or_after(ratios, row["ex_date"])
            return hit[0] if hit else row["ex_date"]

        ordered = group                                   # already in the fixed order
        primary: dict[Component, dict] = {}
        for c, (d, _) in outcome.items():
            holders = [r for r in ordered if c in r["components"]]
            primary[c] = next((r for r in holders if own_session(r) == d), holders[0])
        for row in ordered:
            notes, days = [], []
            for c in row["components"]:
                d, note = outcome[c]
                if d is not None and primary[c] is not row:
                    note = f"same action as the listing with ex-date {primary[c]['ex_date']:%d %b %Y}, counted once"
                elif d is not None:
                    note = note.format(where="on the listed ex-date" if own_session(row) == d else
                                       f"from {d:%d %b %Y}, when the closes moved (listed ex-date "
                                       f"{row['ex_date']:%d %b %Y})")
                notes.append(f"{c.label()}: {note}")
                if d:
                    days.append(d)
            res.decisions[row["key"]] = Decision(max(days) if days else None, "; ".join(notes))

    # face-value changes the exchange's action list does not mention (or lists with a cut-off text)
    listed = [d for r in rows if (a := res.decisions[r["key"]].applied_on) is not None for d in (r["ex_date"], a)]
    for (_, fv0), (d1, fv1) in zip(face_values or [], (face_values or [])[1:], strict=False):
        if not fv0 or not fv1 or fv0 <= 0 or fv1 <= 0 or abs(fv1 / fv0 - 1) < 1e-9:
            continue
        if any(abs((d1 - x).days) <= SAME_ACTION_DAYS for x in listed):
            continue
        c = Component("fv", fv0, fv1)
        f = c.factor
        if abs(math.log(f)) < DETECTABLE:
            continue
        window = [(s, r) for s, r in ratios if d1 - timedelta(days=SEARCH_DAYS) <= s <= d1 + timedelta(days=SEARCH_DAYS)]
        hits = [(e, s, r) for s, r in window if (e := _fits(f, r)) is not None]
        if not hits:
            continue
        _, s, r = min(hits)
        apply(s, [c])
        res.derived.append({"ex_date": s, "seen_on": d1, "face_from": fv0, "face_to": fv1, "factor": f,
                            "note": f"derived: face value changed from {_n(fv0)} to {_n(fv1)} in the exchange's "
                                    f"market-cap file on {d1:%d %b %Y}; applied on {s:%d %b %Y}, close moved {_move_text(r)}"})

    for d, comps in applied.items():
        res.factors.append((d, _product(comps)))
    res.factors.sort()
    return res


def cumulative_factors(actions: list[tuple]) -> list[tuple]:
    """[(ex_date, factor)] -> [(ex_date, factor, cum_factor)] sorted by ex_date.

    cum_factor at an ex-date is the product of that action's factor and every later one;
    it applies to all bars dated before that ex-date (and on/after the previous ex-date).
    Several actions on one ex-date are multiplied together.
    """
    merged: dict = {}
    for ex_date, factor in actions:
        if factor is None or factor <= 0:
            continue
        merged[ex_date] = merged.get(ex_date, 1.0) * factor
    ordered = sorted(merged.items())
    out = []
    running = 1.0
    for ex_date, factor in reversed(ordered):
        running *= factor
        out.append((ex_date, factor, running))
    return list(reversed(out))


def adjust_per_share(value: float | None, cum_factor: float | None) -> float | None:
    """Restate a historical per-share figure (EPS, DPS, BVPS) onto today's share base."""
    if value is None:
        return None
    return value * (cum_factor if cum_factor else 1.0)


def adjust_share_count(shares: float | None, cum_factor: float | None) -> float | None:
    """Restate a historical share count onto today's share base."""
    if shares is None:
        return None
    return shares / (cum_factor if cum_factor else 1.0)
