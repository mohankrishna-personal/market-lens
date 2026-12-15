"""The scorecard: six pillars scored 0-10 against peers, and the 0-100 composite built from them.

Our own transparent model (no platform's scoring formula is copied). Each pillar is the weighted
average of its inputs' percentile ranks within the company's peer group; the weights are
editable in Settings and the full working is shown on the Scorecard tab.
"""
from __future__ import annotations

from dataclasses import dataclass

from .core import num


@dataclass(frozen=True)
class Input:
    key: str                  # a screener field, or a value computed for the scorecard
    name: str
    higher_is_better: bool
    weight: float = 1.0
    absolute: bool = False    # True: the value is already a 0-100 score, not ranked against peers
    lenders: bool | None = None   # None: everyone; True: banks/NBFCs only; False: everyone else


PILLARS: dict[str, dict] = {
    "performance": {"title": "Performance", "what": "How the share and the business have done.", "inputs": [
        Input("return_1y", "1-year return", True), Input("price_cagr_5y", "5-year price CAGR", True),
        Input("sales_growth_3y", "Sales growth, 3 years", True), Input("profit_growth_3y", "Profit growth, 3 years", True)]},
    "growth": {"title": "Growth", "what": "Recent growth and whether it is speeding up.", "inputs": [
        Input("sales_growth_qtr_yoy", "Latest quarter sales growth (YoY)", True),
        Input("profit_growth_qtr_yoy", "Latest quarter profit growth (YoY)", True),
        Input("sales_acceleration", "Quarterly sales growth minus 3-year pace", True),
        Input("eps_growth_3y", "EPS growth, 3 years", True)]},
    "profitability": {"title": "Profitability", "what": "What the business earns on capital and sales.", "inputs": [
        Input("roe", "ROE", True), Input("npm", "Net profit margin", True),
        Input("cfo_margin", "Operating cash flow / sales", True, lenders=False), Input("roa", "ROA", True, lenders=True)]},
    "valuation": {"title": "Valuation", "what": "Price against earnings, book and cash flow: versus peers and its own history. Cheaper scores higher.", "inputs": [
        Input("pe", "P/E vs peers", False), Input("pb", "P/B vs peers", False),
        Input("p_cfo", "P/CFO vs peers", False, lenders=False), Input("ev_ebitda", "EV/EBITDA vs peers", False, lenders=False),
        Input("pe_vs_own", "P/E vs its own 5-year median", False)]},
    "health": {"title": "Financial health", "what": "Borrowing, the ability to service it, and balance-sheet strength.", "inputs": [
        Input("debt_to_equity", "Debt to equity", False, lenders=False), Input("interest_coverage", "Interest coverage", True, lenders=False),
        Input("altman_z", "Altman Z-score", True, lenders=False),
        Input("nnpa_pct", "Net NPA %", False, lenders=True), Input("cet1_pct", "CET1 capital %", True, lenders=True),
        Input("roa", "ROA", True, lenders=True)]},
    "entry": {"title": "Entry point", "what": "Where the price sits against its own valuation history and its recent trend.", "inputs": [
        Input("pe_vs_own", "Valuation zone (P/E vs own median)", False),
        Input("above_dma_50", "Price vs 50-day average", True), Input("above_dma_200", "Price vs 200-day average", True),
        Input("rsi_fit", "RSI closeness to 60", True, absolute=True)]},
}

COMPOSITE_GROUPS: dict[str, dict] = {
    "durability": {"title": "Durability", "pillars": ["profitability", "health", "growth"], "extra": []},
    "valuation": {"title": "Valuation", "pillars": ["valuation"], "extra": []},
    "momentum": {"title": "Momentum", "pillars": ["performance", "entry"], "extra": ["rs_rank"]},
}
DEFAULT_COMPOSITE_WEIGHTS = {"durability": 40.0, "valuation": 30.0, "momentum": 30.0}
MIN_PEERS = 5


def default_weights() -> dict:
    return {"pillars": {p: {i.key: i.weight for i in spec["inputs"]} for p, spec in PILLARS.items()},
            "composite": dict(DEFAULT_COMPOSITE_WEIGHTS)}


def merge_weights(saved: dict | None) -> dict:
    """My saved weights over the defaults; unknown keys and negative numbers are ignored."""
    out = default_weights()
    if not isinstance(saved, dict):
        return out
    for pillar, inputs in (saved.get("pillars") or {}).items():
        if pillar in out["pillars"] and isinstance(inputs, dict):
            for key, w in inputs.items():
                if key in out["pillars"][pillar] and num(w) is not None and float(w) >= 0:
                    out["pillars"][pillar][key] = float(w)
    for key, w in (saved.get("composite") or {}).items():
        if key in out["composite"] and num(w) is not None and float(w) >= 0:
            out["composite"][key] = float(w)
    return out


def rsi_fit(rsi: float | None) -> float | None:
    """100 at RSI 60, falling 2.5 points for each point away (so 20 and 100 both score 0)."""
    r = num(rsi)
    return None if r is None else max(0.0, 100.0 - abs(r - 60.0) * 2.5)


def percentile_ranks(values: dict[str, float | None], higher_is_better: bool = True) -> dict[str, float | None]:
    """0-100 percentile of each value among the non-missing ones (ties share the average rank).
    100 is always the best: for a lower-is-better input the ordering is reversed."""
    present = sorted((float(v), k) for k, v in values.items() if v is not None and num(v) is not None)
    out: dict[str, float | None] = {k: None for k in values}
    n = len(present)
    if n == 0:
        return out
    if n == 1:
        out[present[0][1]] = 50.0
        return out
    i = 0
    while i < n:
        j = i
        while j + 1 < n and present[j + 1][0] == present[i][0]:
            j += 1
        rank = (i + j) / 2.0
        pct = rank / (n - 1) * 100.0
        for k in range(i, j + 1):
            out[present[k][1]] = pct if higher_is_better else 100.0 - pct
        i = j + 1
    return out


def applies(inp: Input, is_lender: bool) -> bool:
    return inp.lenders is None or inp.lenders == is_lender


def pillar_score(pillar: str, percentiles: dict[str, float | None], weights: dict[str, float], is_lender: bool) -> dict:
    """0-10 score from input percentiles. At least half of the applicable inputs must be known."""
    rows, total_w, acc = [], 0.0, 0.0
    usable = [i for i in PILLARS[pillar]["inputs"] if applies(i, is_lender)]
    for inp in usable:
        w = float(weights.get(inp.key, inp.weight))
        p = num(percentiles.get(inp.key))
        rows.append({"key": inp.key, "name": inp.name, "weight": w, "percentile": p, "higher_is_better": inp.higher_is_better,
                     "absolute": inp.absolute})
        if p is not None and w > 0:
            total_w += w
            acc += w * p
    known = sum(1 for r in rows if r["percentile"] is not None and r["weight"] > 0)
    counted = sum(1 for r in rows if r["weight"] > 0)
    if counted == 0 or known * 2 < counted or total_w == 0:
        return {"pillar": pillar, "score": None, "inputs": rows,
                "reason": f"only {known} of {counted} inputs are available" if counted else "every input has a weight of zero"}
    return {"pillar": pillar, "score": acc / total_w / 10.0, "inputs": rows, "reason": None}


def light(score: float | None) -> str | None:
    """Traffic light: green from 7, amber from 4, red below."""
    s = num(score)
    if s is None:
        return None
    return "green" if s >= 7 else "amber" if s >= 4 else "red"


def composite(pillar_scores: dict[str, float | None], rs_rank: float | None, weights: dict[str, float]) -> dict:
    """0-100: weighted mix of durability, valuation and momentum. A missing group is left out and
    the others re-weighted; with fewer than two groups there is no composite."""
    groups = []
    for key, spec in COMPOSITE_GROUPS.items():
        parts = [num(pillar_scores.get(p)) for p in spec["pillars"]]
        vals = [p * 10.0 for p in parts if p is not None]
        if "rs_rank" in spec["extra"] and num(rs_rank) is not None:
            vals.append(float(rs_rank))                # type: ignore[arg-type]
        groups.append({"key": key, "title": spec["title"], "score": sum(vals) / len(vals) if vals else None,
                       "weight": float(weights.get(key, DEFAULT_COMPOSITE_WEIGHTS[key])),
                       "from": [*spec["pillars"], *spec["extra"]]})
    usable = [g for g in groups if g["score"] is not None and g["weight"] > 0]
    total_w = sum(g["weight"] for g in usable)
    if len(usable) < 2 or total_w == 0:
        return {"score": None, "groups": groups, "reason": "needs at least two of durability, valuation and momentum"}
    return {"score": sum(g["score"] * g["weight"] for g in usable) / total_w, "groups": groups,
            "reason": None if len(usable) == len(groups) else "re-weighted: " + ", ".join(
                g["title"] for g in groups if g not in usable) + " not available"}
