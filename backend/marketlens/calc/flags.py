"""Red flags and the forensics score.

Each check is a small transparent rule. It returns whether it fired, why, the numbers behind
it and the period concerned, or says that it could not be checked (and why). Nothing is
inferred when data is missing: an unchecked item is reported as unchecked.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from . import models
from .core import div, growth_pct, num
from .ratios import resolve

SEVERITY_PENALTY = {"high": 20.0, "medium": 10.0, "low": 5.0}


@dataclass
class Flag:
    id: str
    title: str
    triggered: bool | None            # None: could not be checked
    severity: str = "medium"          # high | medium | low (meaningful when triggered)
    why: str = ""
    numbers: dict = field(default_factory=dict)
    period: str | None = None
    group: str = "statements"         # statements | ownership | events | market

    def to_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "triggered": self.triggered, "severity": self.severity, "why": self.why,
                "numbers": {k: (num(v) if not isinstance(v, str) else v) for k, v in self.numbers.items()},
                "period": self.period, "group": self.group}


@dataclass
class FlagInputs:
    annual: list[tuple[date, dict]]                         # oldest first; share counts restated for splits/bonuses
    is_lender: bool = False
    is_financial: bool = False
    market_cap: float | None = None
    pledge: list[tuple[date, float | None]] = field(default_factory=list)       # (as of, pledged % of promoter holding), oldest first
    promoter: list[tuple[date, float | None]] = field(default_factory=list)     # (quarter, promoter %), oldest first
    auditor_events: list[dict] | None = None                # None: announcements not loaded
    rating_actions: list[dict] | None = None                # None: ratings not loaded
    surveillance: bool | None = None                        # None: lists not fetched yet
    surveillance_lists: list[str] = field(default_factory=list)  # e.g. ["ASM-LT Stage I"]


def _fy(d: date) -> str:
    return f"FY to {d.strftime('%b %Y')}"


def _roce(cur: dict, prev: dict | None) -> float | None:
    ebit = resolve(cur, "ebit")
    ce, ce_p = resolve(cur, "capital_employed"), resolve(prev or {}, "capital_employed")
    base = (ce + ce_p) / 2 if ce is not None and ce_p is not None else ce
    return ebit / base * 100 if ebit is not None and base and base > 0 else None


def _opm(d: dict) -> float | None:
    op, rev = resolve(d, "operating_profit"), resolve(d, "revenue")
    return op / rev * 100 if op is not None and rev else None


def evaluate(x: FlagInputs) -> list[Flag]:
    flags: list[Flag] = []
    ann = [(d, i) for d, i in x.annual if i]
    cur_d, cur = ann[-1] if ann else (None, {})
    prev = ann[-2][1] if len(ann) >= 2 else {}
    back3 = ann[-4] if len(ann) >= 4 else None
    period = _fy(cur_d) if cur_d else None
    need = "needs financial statements" if not ann else None

    def unchecked(id: str, title: str, why: str, group: str = "statements") -> None:
        flags.append(Flag(id, title, None, why=why, group=group))

    # ---- ownership
    pl: list[tuple[date, float]] = [(d, float(v)) for d, v in x.pledge if v is not None and num(v) is not None]
    if not pl:
        unchecked("pledge_level", "Promoter shares pledged", "no pledge disclosure is loaded for this company", "ownership")
        unchecked("pledge_rising", "Promoter pledge rising", "no pledge disclosure is loaded for this company", "ownership")
    else:
        d, v = pl[-1]
        sev = "high" if v >= 25 else "medium"
        flags.append(Flag("pledge_level", "Promoter shares pledged", v >= 10, sev,
                          f"{v:.1f}% of the promoters' shares are pledged or encumbered." if v >= 10 else
                          f"{v:.1f}% of the promoters' shares are pledged or encumbered (below the 10% line).",
                          {"pledged_pct_of_promoter_holding": v}, f"as of {d.isoformat()}", "ownership"))
        earlier = [p for p in pl[:-1] if (d - p[0]).days <= 460]
        if earlier:
            d0, v0 = earlier[0]
            rise = v - v0
            flags.append(Flag("pledge_rising", "Promoter pledge rising", rise >= 5, "high" if rise >= 15 else "medium",
                              f"Pledged share of promoter holding moved from {v0:.1f}% to {v:.1f}%.",
                              {"earlier_pct": v0, "latest_pct": v, "change_points": rise}, f"{d0.isoformat()} to {d.isoformat()}", "ownership"))
        else:
            unchecked("pledge_rising", "Promoter pledge rising", "only one pledge disclosure is loaded, so there is no trend yet", "ownership")
    pr: list[tuple[date, float]] = [(d, float(v)) for d, v in x.promoter if v is not None and num(v) is not None]
    if len(pr) >= 5:
        (d0, v0), (d1, v1) = pr[-5], pr[-1]
        fall = v0 - v1
        flags.append(Flag("promoter_selling", "Promoter holding falling", fall >= 2, "high" if fall >= 5 else "medium",
                          f"Promoter holding moved from {v0:.2f}% to {v1:.2f}% over four quarters.",
                          {"year_ago_pct": v0, "latest_pct": v1, "change_points": -fall}, f"{d0.isoformat()} to {d1.isoformat()}", "ownership"))
    else:
        unchecked("promoter_selling", "Promoter holding falling", "needs five quarters of shareholding", "ownership")

    # ---- market
    if x.surveillance is None:
        unchecked("surveillance", "On an exchange surveillance list (ASM/GSM)", "the ASM and GSM lists have not been fetched yet", "market")
    else:
        flags.append(Flag("surveillance", "On an exchange surveillance list (ASM/GSM)", x.surveillance, "high",
                          (f"The exchange has it under surveillance: {', '.join(x.surveillance_lists)}." if x.surveillance_lists
                           else "The stock is on an ASM or GSM list.") if x.surveillance else "Not on the ASM or GSM lists.",
                          group="market"))

    # ---- statements (non-lenders)
    if x.is_lender:
        for id_, title in (("interest_cover", "Low interest coverage"), ("debt_rising", "Debt rising"),
                           ("cash_vs_profit", "Profit not backed by operating cash"), ("working_capital", "Receivables or inventory outgrowing sales")):
            unchecked(id_, title, "not applied to banks and NBFCs: borrowing and lending are their business")
        g, n = num(cur.get("gnpa_pct")), num(cur.get("nnpa_pct"))
        g0 = num(prev.get("gnpa_pct"))
        if g is None:
            unchecked("asset_quality", "Bad loans high or rising", "gross NPA is not in the loaded statements")
        else:
            rising = g0 is not None and g - g0 >= 1.0
            high = g >= 5 or (n is not None and n >= 3)
            flags.append(Flag("asset_quality", "Bad loans high or rising", high or rising, "high" if high else "medium",
                              f"Gross NPA {g:.2f}%" + (f", net NPA {n:.2f}%" if n is not None else "") +
                              (f"; gross NPA was {g0:.2f}% a year earlier." if g0 is not None else "."),
                              {"gross_npa_pct": g, "net_npa_pct": n, "gross_npa_pct_year_ago": g0}, period))
    elif need:
        for id_, title in (("interest_cover", "Low interest coverage"), ("debt_rising", "Debt rising"),
                           ("cash_vs_profit", "Profit not backed by operating cash"), ("working_capital", "Receivables or inventory outgrowing sales")):
            unchecked(id_, title, need)
    else:
        ebit, interest = resolve(cur, "ebit"), num(cur.get("interest"))
        cover = div(ebit, interest) if interest else None
        cover_p = div(resolve(prev, "ebit"), num(prev.get("interest"))) if num(prev.get("interest")) else None
        if interest is None or ebit is None:
            unchecked("interest_cover", "Low interest coverage", "EBIT or interest is missing")
        elif interest == 0:
            flags.append(Flag("interest_cover", "Low interest coverage", False, "low", "No interest cost was reported.", {"interest": 0.0}, period))
        else:
            falling = cover_p is not None and cover_p > 0 and cover < cover_p * 0.6 and cover < 5      # type: ignore[operator]
            low = cover < 3                                                                            # type: ignore[operator]
            flags.append(Flag("interest_cover", "Low interest coverage", low or falling, "high" if cover < 1.5 else "medium",  # type: ignore[operator]
                              f"EBIT covers interest {cover:.1f} times" + (f" (was {cover_p:.1f} times a year earlier)." if cover_p is not None else "."),
                              {"ebit": ebit, "interest": interest, "coverage": cover, "coverage_year_ago": cover_p}, period))
        debt, debt_p = num(cur.get("borrowings")), num(prev.get("borrowings"))
        de, de_p = div(debt, resolve(cur, "equity")), div(debt_p, resolve(prev, "equity"))
        if debt is None or debt_p is None or de is None:
            unchecked("debt_rising", "Debt rising", "borrowings for two consecutive years are needed")
        else:
            g = growth_pct(debt, debt_p)[0]
            fired = (g is not None and g > 25 and de > 1) or (de_p is not None and de - de_p > 0.5)
            flags.append(Flag("debt_rising", "Debt rising", fired, "high" if de > 2 else "medium",
                              f"Borrowings moved from {debt_p:,.0f} to {debt:,.0f} crore; debt to equity is {de:.2f}" +
                              (f" (was {de_p:.2f})." if de_p is not None else "."),
                              {"borrowings": debt, "borrowings_year_ago": debt_p, "debt_to_equity": de, "debt_to_equity_year_ago": de_p}, period))
        last3 = [i for _, i in ann[-3:]]
        cfo3 = [num(i.get("cfo")) for i in last3]
        pat3 = [resolve(i, "pat") for i in last3]
        if x.is_financial:
            unchecked("cash_vs_profit", "Profit not backed by operating cash", "not applied to financial companies")
        elif len(last3) < 3 or any(v is None for v in cfo3 + pat3):
            unchecked("cash_vs_profit", "Profit not backed by operating cash", "needs three years of cash flow and profit")
        else:
            c, p = sum(cfo3), sum(pat3)                       # type: ignore[arg-type]
            fired = p > 0 and c < 0.5 * p
            flags.append(Flag("cash_vs_profit", "Profit not backed by operating cash", fired, "high" if c < 0 else "medium",
                              f"Over three years, cash from operations was {c:,.0f} crore against net profit of {p:,.0f} crore.",
                              {"cfo_3y": c, "net_profit_3y": p, "ratio": div(c, p)}, f"3 years to {cur_d.strftime('%b %Y')}"))  # type: ignore[union-attr]
        rev, rev_p = resolve(cur, "revenue"), resolve(prev, "revenue")
        sales_g = growth_pct(rev, rev_p)[0]
        parts = []
        nums: dict = {"sales_growth_pct": sales_g}
        checked = False
        for key, label in (("receivables", "Receivables"), ("inventory", "Inventory")):
            a, b = num(cur.get(key)), num(prev.get(key))
            g = growth_pct(a, b)[0]
            if g is None or sales_g is None or not rev:
                continue
            checked = True
            nums[f"{key}_growth_pct"] = g
            if g - sales_g > 15 and a / rev > 0.05:           # type: ignore[operator]
                parts.append(f"{label} grew {g:.0f}% while sales grew {sales_g:.0f}%")
        if x.is_financial:
            unchecked("working_capital", "Receivables or inventory outgrowing sales", "not applied to financial companies")
        elif not checked:
            unchecked("working_capital", "Receivables or inventory outgrowing sales", "needs receivables or inventory for two consecutive years")
        else:
            flags.append(Flag("working_capital", "Receivables or inventory outgrowing sales", bool(parts), "medium",
                              "; ".join(parts) + "." if parts else "Receivables and inventory grew no faster than sales (within 15 points).", nums, period))

    # ---- statements (everyone)
    if need:
        for id_, title in (("returns_falling", "Falling ROCE or margins"), ("dilution", "Frequent equity dilution"),
                           ("exceptional", "Large exceptional items"), ("models", "Accounting-quality models")):
            unchecked(id_, title, need)
    else:
        if x.is_lender:
            unchecked("returns_falling", "Falling ROCE or margins", "not applied to banks and NBFCs (see ROA and asset quality)")
        elif back3 is None:
            unchecked("returns_falling", "Falling ROCE or margins", "needs four years of statements")
        else:
            r1, r0 = _roce(cur, prev), _roce(back3[1], None)
            m1, m0 = _opm(cur), _opm(back3[1])
            bits, nums = [], {"roce": r1, "roce_3y_ago": r0, "opm": m1, "opm_3y_ago": m0}
            if r1 is not None and r0 is not None and r0 - r1 >= 5:
                bits.append(f"ROCE fell from {r0:.1f}% to {r1:.1f}%")
            if m1 is not None and m0 is not None and m0 - m1 >= 5:
                bits.append(f"operating margin fell from {m0:.1f}% to {m1:.1f}%")
            if r1 is None and m1 is None or r0 is None and m0 is None:
                unchecked("returns_falling", "Falling ROCE or margins", "ROCE and operating margin could not be computed for both years")
            else:
                flags.append(Flag("returns_falling", "Falling ROCE or margins", bool(bits), "medium",
                                  (" and ".join(bits) + " over three years.") if bits else "ROCE and operating margin have not fallen by 5 points over three years.",
                                  nums, f"{_fy(back3[0])} to {period}"))
        shares = [(d, num(i.get("shares_outstanding"))) for d, i in ann[-4:]]
        shares = [(d, s) for d, s in shares if s]
        if len(shares) < 2:
            unchecked("dilution", "Frequent equity dilution", "share counts for at least two years are needed")
        else:
            total = (shares[-1][1] / shares[0][1] - 1) * 100            # type: ignore[operator]
            ups = len([1 for (_, a), (_, b) in zip(shares, shares[1:], strict=False) if b > a * 1.02])   # type: ignore[operator]
            fired = total > 10 or ups >= 2
            flags.append(Flag("dilution", "Frequent equity dilution", fired, "medium",
                              f"The share count (restated for splits and bonuses) changed {total:+.1f}% over {len(shares) - 1} year(s); "
                              f"it rose by more than 2% in {ups} of them.",
                              {"shares_start": shares[0][1], "shares_latest": shares[-1][1], "change_pct": total, "years_with_increase": ups},
                              f"{_fy(shares[0][0])} to {period}"))
        exc, pbt = num(cur.get("exceptional_items")), num(cur.get("pbt"))
        years_with = sum(1 for _, i in ann[-5:] if abs(num(i.get("exceptional_items")) or 0.0) > 0)
        if exc is None or pbt is None:
            unchecked("exceptional", "Large exceptional items", "exceptional items are not reported separately in the loaded statements")
        else:
            share = abs(exc) / abs(pbt) * 100 if pbt else None
            fired = (share is not None and share > 20) or years_with >= 3
            flags.append(Flag("exceptional", "Large exceptional items", fired, "medium",
                              (f"Exceptional items of {exc:,.0f} crore are {share:.0f}% of profit before tax" if share is not None else
                               f"Exceptional items of {exc:,.0f} crore") + f"; reported in {years_with} of the last {min(5, len(ann))} years.",
                              {"exceptional_items": exc, "pbt": pbt, "share_of_pbt_pct": share, "years_with_exceptionals": years_with}, period))
        if x.is_financial:
            unchecked("models", "Accounting-quality models", "Altman Z and Beneish M are not meaningful for financial companies")
        else:
            z = models.altman_z(cur, x.market_cap)
            m = models.beneish_m(cur, prev) if prev else {"score": None, "flag": None, "reason": "needs two years"}
            if z["score"] is None and m["score"] is None:
                unchecked("models", "Accounting-quality models", f"Altman Z: {z['reason']}; Beneish M: {m['reason']}")
            else:
                bits = []
                if z["score"] is not None and z["zone"] == "distress":
                    bits.append(f"Altman Z-score of {z['score']:.2f} is in the distress zone (below 1.81)")
                if m["score"] is not None and m["flag"]:
                    bits.append(f"Beneish M-score of {m['score']:.2f} is above -1.78")
                flags.append(Flag("models", "Accounting-quality models", bool(bits),
                                  "high" if z["score"] is not None and z["zone"] == "distress" else "medium",
                                  "; ".join(bits) + "." if bits else "Altman Z and Beneish M show nothing unusual"
                                  + ("" if z["score"] is not None and m["score"] is not None else " (one of the two could not be computed)") + ".",
                                  {"altman_z": z["score"], "beneish_m": m["score"]}, period))

    # ---- events
    if x.auditor_events is None:
        unchecked("auditor", "Auditor resignation or change", "no announcements are loaded for this company", "events")
    else:
        hits = x.auditor_events
        resign = [h for h in hits if "resign" in (h.get("subject") or "").lower() or "resign" in (h.get("text") or "").lower()]
        flags.append(Flag("auditor", "Auditor resignation or change", bool(hits), "high" if resign else "low",
                          f"{len(hits)} announcement(s) about the auditors in the last two years" +
                          (f", including {len(resign)} mentioning a resignation." if resign else ".") if hits else
                          "No auditor announcements in the last two years.",
                          {"announcements": len(hits), "resignations": len(resign)},
                          hits[0]["date"] if hits else None, "events"))
    if x.rating_actions is None:
        unchecked("rating", "Credit rating downgrade", "no credit-rating disclosures are loaded for this company", "events")
    else:
        downs = [r for r in x.rating_actions if "downgrad" in (r.get("action") or "").lower()]
        flags.append(Flag("rating", "Credit rating downgrade", bool(downs), "high",
                          f"{len(downs)} downgrade(s) disclosed in the last two years; latest: {downs[0].get('agency')} to {downs[0].get('rating')}." if downs
                          else f"No downgrade among {len(x.rating_actions)} rating disclosure(s) in the last two years.",
                          {"disclosures": len(x.rating_actions), "downgrades": len(downs)}, downs[0].get("date") if downs else None, "events"))
    unchecked("related_party", "Large related-party transactions", "needs figures from the annual report that are not filed as structured data: search the annual report on the Documents page", "events")
    unchecked("contingent", "Contingent liabilities", "needs figures from the annual report that are not filed as structured data: search the annual report on the Documents page", "events")
    return flags


def forensics_score(flags: list[Flag]) -> dict:
    """100 minus a penalty for every flag that fired (high 20, medium 10, low 5), over the checks that
    could be evaluated. With fewer than four evaluated checks there is no score."""
    evaluated = [f for f in flags if f.triggered is not None]
    fired = [f for f in evaluated if f.triggered]
    if len(evaluated) < 4:
        return {"score": None, "evaluated": len(evaluated), "total": len(flags), "fired": len(fired),
                "reason": f"only {len(evaluated)} of {len(flags)} checks could be evaluated"}
    penalty = sum(SEVERITY_PENALTY[f.severity] for f in fired)
    return {"score": max(0.0, 100.0 - penalty), "evaluated": len(evaluated), "total": len(flags), "fired": len(fired), "reason": None}
