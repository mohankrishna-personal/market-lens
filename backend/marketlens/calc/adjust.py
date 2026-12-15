"""Corporate actions: read the exchange's purpose text and derive price-adjustment factors.

Convention: `factor` multiplies every price BEFORE the ex-date (and divides volumes), so a
1:1 bonus or a Rs 10 -> Rs 5 split both have factor 0.5. Dividends, rights, buybacks and
demergers are recorded and shown as chart markers but do not adjust prices in Phase 1
(price-return charts); that is stated in the UI.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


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
# "FV SPLT FRM RS 5 TO RE 1", "FVSPLT FRM RS 10 TO RS 2", "FACE VALUE SPLIT ... FROM RS 10/- ... TO RS 2/-",
# "CNSLDATNRE1 TO RS10"
_FACE_CHANGE = re.compile(
    rf"(?:FRO?M|FR)?\s*(?:RS|RE|INR)\.?\s*{_NUM}\s*(?:/-)?\s*(?:PER\s+SHARE\s+)?TO\s*(?:RS|RE|INR)?\.?\s*{_NUM}"
)
_BONUS = re.compile(rf"BONUS\D{{0,12}}?{_NUM}\s*:\s*{_NUM}")
_RIGHTS = re.compile(rf"RIGHTS?\D{{0,12}}?{_NUM}\s*:\s*{_NUM}")
_DIV_AMOUNT = re.compile(rf"(?:RS|RE|INR)\.?\s*{_NUM}")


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

    if is_split or is_consol:
        m = _FACE_CHANGE.search(text)
        face_from = float(m.group(1)) if m else None
        face_to = float(m.group(2)) if m else None
        factor = split_factor(face_from, face_to) if m else None
        kind = "consolidation" if (factor is not None and factor > 1) or (is_consol and not is_split) else "split"
        action = ParsedAction(kind, face_from=face_from, face_to=face_to, factor=factor)
        if bonus:  # rare combined filing: apply both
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
