"""Standard published models: Piotroski F-score, Altman Z-score, Beneish M-score.

Inputs are plain dicts of canonical line items for consecutive financial years. Every model
returns its components with the numbers used, and says which parts could not be evaluated:
a score is only given when all of its parts are known, never padded with assumptions.
"""
from __future__ import annotations

from .core import div, num
from .ratios import resolve

NOT_FOR_FINANCIALS = "not meaningful for banks, NBFCs and insurers"


def _gross_margin(d: dict) -> tuple[float | None, str]:
    """(margin as a fraction, which definition was used)."""
    rev = resolve(d, "revenue")
    costs = [num(d.get(k)) for k in ("raw_material_cost", "purchases_stock_in_trade", "change_in_inventory")]
    if rev and any(c is not None for c in costs):
        return (rev - sum(c for c in costs if c is not None)) / rev, "gross margin (sales less materials, traded goods and stock change)"
    op = resolve(d, "operating_profit")
    if rev and op is not None:
        return op / rev, "operating margin (material costs are not reported separately)"
    return None, "margin"


def _comp(id: str, name: str, passed: bool | None, detail: str, **inputs) -> dict:
    return {"id": id, "name": name, "pass": passed, "detail": detail, "inputs": {k: num(v) for k, v in inputs.items()}}


def piotroski(cur: dict, prev: dict, prev2: dict | None = None, financial: bool = False) -> dict:
    """Nine pass/fail tests of profitability, balance-sheet strength and efficiency (Piotroski, 2000).

    `cur`, `prev`, `prev2` are the latest year, the year before and the year before that. Share counts
    must already be restated for splits and bonuses.
    """
    if financial:
        return {"id": "piotroski", "score": None, "max": 9, "passed": None, "evaluated": 0, "components": [], "reason": NOT_FOR_FINANCIALS}
    prev2 = prev2 or {}
    c, p = (lambda k: resolve(cur, k)), (lambda k: resolve(prev, k))
    pat, pat_p = c("pat"), p("pat")
    ta, ta_p, ta_pp = c("total_assets"), p("total_assets"), resolve(prev2, "total_assets")
    cfo = num(cur.get("cfo"))
    roa = div(pat, ta_p if ta_p else ta)
    roa_p = div(pat_p, ta_pp if ta_pp else ta_p)
    lev, lev_p = div(c("borrowings"), ta), div(p("borrowings"), ta_p)
    cr = div(num(cur.get("current_assets")), num(cur.get("current_liabilities")))
    cr_p = div(num(prev.get("current_assets")), num(prev.get("current_liabilities")))
    sh, sh_p = num(cur.get("shares_outstanding")), num(prev.get("shares_outstanding"))
    gm, gm_kind = _gross_margin(cur)
    gm_p, _ = _gross_margin(prev)
    at, at_p = div(c("revenue"), ta_p if ta_p else ta), div(p("revenue"), ta_pp if ta_pp else ta_p)

    def gt(a, b) -> bool | None:
        return None if a is None or b is None else a > b

    comps = [
        _comp("f_roa", "Profitable", None if pat is None else pat > 0, "Net profit is positive", net_profit=pat),
        _comp("f_cfo", "Operating cash flow positive", None if cfo is None else cfo > 0, "Cash from operations is positive", cfo=cfo),
        _comp("f_droa", "Return on assets improved", gt(roa, roa_p), "ROA higher than the year before", roa=roa, roa_prev=roa_p),
        _comp("f_accrual", "Cash flow exceeds profit", gt(cfo, pat), "Cash from operations is above net profit", cfo=cfo, net_profit=pat),
        _comp("f_dlever", "Leverage fell", None if lev is None or lev_p is None else lev <= lev_p,
              "Borrowings / total assets no higher than the year before", leverage=lev, leverage_prev=lev_p),
        _comp("f_dliquid", "Liquidity improved", gt(cr, cr_p), "Current ratio higher than the year before", current_ratio=cr, current_ratio_prev=cr_p),
        _comp("f_eq", "No new shares", None if sh is None or sh_p is None else sh <= sh_p * 1.001,
              "Share count (restated for splits and bonuses) did not rise", shares=sh, shares_prev=sh_p),
        _comp("f_dmargin", "Margin improved", gt(gm, gm_p), f"Higher {gm_kind} than the year before", margin=gm, margin_prev=gm_p),
        _comp("f_dturn", "Asset turnover improved", gt(at, at_p), "Sales / assets higher than the year before", turnover=at, turnover_prev=at_p),
    ]
    evaluated = [x for x in comps if x["pass"] is not None]
    passed = sum(1 for x in evaluated if x["pass"])
    complete = len(evaluated) == 9
    return {"id": "piotroski", "score": passed if complete else None, "max": 9, "passed": passed, "evaluated": len(evaluated),
            "components": comps,
            "reason": None if complete else f"{9 - len(evaluated)} of the 9 tests could not be evaluated from the loaded statements"}


ALTMAN_ZONES = [(2.99, "safe"), (1.81, "grey")]


def altman_z(d: dict, market_cap: float | None, financial: bool = False) -> dict:
    """Altman Z-score (1968, listed manufacturers): 1.2 A + 1.4 B + 3.3 C + 0.6 D + 1.0 E."""
    if financial:
        return {"id": "altman_z", "score": None, "zone": None, "components": [], "reason": NOT_FOR_FINANCIALS}
    ta = resolve(d, "total_assets")
    equity = resolve(d, "equity")
    ca, cl = num(d.get("current_assets")), num(d.get("current_liabilities"))
    liabilities = None if ta is None or equity is None else ta - equity - (num(d.get("minority_interest")) or 0.0)
    a = div(None if ca is None or cl is None else ca - cl, ta)
    b = div(num(d.get("reserves")), ta)
    c = div(resolve(d, "ebit"), ta)
    dd = div(market_cap, liabilities) if (liabilities or 0) > 0 else None
    e = div(resolve(d, "revenue"), ta)
    comps = [
        _comp("z_wc", "Working capital / total assets", None, "weight 1.2", value=a, weight=1.2),
        _comp("z_re", "Reserves / total assets", None, "weight 1.4 (reserves stand in for retained earnings)", value=b, weight=1.4),
        _comp("z_ebit", "EBIT / total assets", None, "weight 3.3", value=c, weight=3.3),
        _comp("z_mve", "Market cap / total liabilities", None, "weight 0.6", value=dd, weight=0.6),
        _comp("z_sales", "Sales / total assets", None, "weight 1.0", value=e, weight=1.0),
    ]
    parts = [a, b, c, dd, e]
    if any(x is None for x in parts):
        missing = [cmp["name"] for cmp, x in zip(comps, parts, strict=True) if x is None]
        return {"id": "altman_z", "score": None, "zone": None, "components": comps, "reason": "missing: " + ", ".join(missing)}
    z = 1.2 * a + 1.4 * b + 3.3 * c + 0.6 * dd + 1.0 * e          # type: ignore[operator]
    zone = next((name for limit, name in ALTMAN_ZONES if z > limit), "distress")
    return {"id": "altman_z", "score": z, "zone": zone, "components": comps, "reason": None}


BENEISH_THRESHOLD = -1.78


def beneish_m(cur: dict, prev: dict, financial: bool = False) -> dict:
    """Beneish M-score (1999), eight variables. Above -1.78 the accounts deserve a closer look."""
    if financial:
        return {"id": "beneish_m", "score": None, "flag": None, "components": [], "reason": NOT_FOR_FINANCIALS}

    def base(d: dict) -> dict:
        rev, ta = resolve(d, "revenue"), resolve(d, "total_assets")
        equity = resolve(d, "equity")
        sga = None
        parts = [num(d.get("employee_cost")), num(d.get("other_expenses"))]
        if all(x is not None for x in parts):
            sga = sum(x for x in parts if x is not None)
        gm, _ = _gross_margin(d)
        return {"rev": rev, "ta": ta, "rec": num(d.get("receivables")), "gm": gm, "ca": num(d.get("current_assets")),
                "ppe": num(d.get("net_block")), "dep": num(d.get("depreciation")), "sga": sga,
                "tl": None if ta is None or equity is None else ta - equity - (num(d.get("minority_interest")) or 0.0),
                "pat": resolve(d, "pat"), "cfo": num(d.get("cfo"))}

    t, p = base(cur), base(prev)

    def ratio(a, b):
        return div(a, b) if (b or 0) != 0 else None

    def soft(d: dict):
        return None if d["ca"] is None or d["ppe"] is None or not d["ta"] else 1 - (d["ca"] + d["ppe"]) / d["ta"]

    def dep_rate(d: dict):
        return None if d["dep"] is None or d["ppe"] is None or (d["dep"] + d["ppe"]) == 0 else d["dep"] / (d["dep"] + d["ppe"])

    v = {
        "DSRI": ratio(div(t["rec"], t["rev"]), div(p["rec"], p["rev"])),
        "GMI": ratio(p["gm"], t["gm"]),
        "AQI": ratio(soft(t), soft(p)),
        "SGI": ratio(t["rev"], p["rev"]),
        "DEPI": ratio(dep_rate(p), dep_rate(t)),
        "SGAI": ratio(div(t["sga"], t["rev"]), div(p["sga"], p["rev"])),
        "TATA": None if t["pat"] is None or t["cfo"] is None or not t["ta"] else (t["pat"] - t["cfo"]) / t["ta"],
        "LVGI": ratio(div(t["tl"], t["ta"]), div(p["tl"], p["ta"])),
    }
    names = {"DSRI": "Days sales in receivables index", "GMI": "Gross margin index", "AQI": "Asset quality index",
             "SGI": "Sales growth index", "DEPI": "Depreciation index", "SGAI": "Employee and other expenses index",
             "TATA": "Total accruals to total assets", "LVGI": "Leverage index"}
    weights = {"DSRI": 0.920, "GMI": 0.528, "AQI": 0.404, "SGI": 0.892, "DEPI": 0.115, "SGAI": -0.172, "TATA": 4.679, "LVGI": -0.327}
    comps = [_comp("m_" + k.lower(), names[k], None, f"weight {weights[k]:+.3f}", value=v[k], weight=weights[k]) for k in v]
    if any(x is None for x in v.values()):
        return {"id": "beneish_m", "score": None, "flag": None, "components": comps,
                "reason": "missing: " + ", ".join(k for k, x in v.items() if x is None)}
    m = -4.84 + sum(weights[k] * v[k] for k in v)                  # type: ignore[operator]
    return {"id": "beneish_m", "score": m, "flag": m > BENEISH_THRESHOLD, "components": comps, "reason": None}
