"""App data written out as sources the AI can quote: each is a small text table with its period,
basis, unit and where the figures came from. Every number here is one the app already shows
(computed by the central calculation library); nothing is calculated for the AI's benefit, and the
AI is told to copy, never to compute."""
from __future__ import annotations

from . import company, ownership
from . import overview as overview_service
from . import scores as score_service

BASIS = {"C": "consolidated", "S": "standalone"}
ANNUAL_ROWS = [("revenue", "Sales"), ("interest_earned", "Interest earned"), ("nii", "Net interest income"),
               ("operating_profit", "Operating profit"), ("opm", "OPM %"), ("pat", "Net profit"), ("eps", "EPS Rs")]
BS_ROWS = [("borrowings", "Borrowings"), ("deposits", "Deposits"), ("advances", "Advances"), ("cash", "Cash and bank"),
           ("total_assets", "Total assets")]
CF_ROWS = [("cfo", "Cash from operations"), ("capex", "Capital expenditure"), ("fcf", "Free cash flow")]
RATIO_ROWS = ["roe", "roce", "roa", "nim", "debt_to_equity", "interest_coverage", "cfo_to_pat", "debtor_days", "inventory_days"]


def fmt(v, unit: str = "") -> str:
    """A figure as text: Indian digit grouping for amounts, two decimals for ratios, '—' when missing."""
    if v is None:
        return "—"
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v)
    if unit in ("pct", "x", "days", "INR") or abs(x) < 1000:
        s = f"{x:.2f}".rstrip("0").rstrip(".") if unit != "INR" else f"{x:.2f}"
        return s if s not in ("-0", "") else "0"
    n = int(round(abs(x)))
    digits = str(n)
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups) + "," + tail
    return ("-" if x < 0 else "") + digits


def _name(head: dict) -> str:
    sym = head.get("nse_symbol") or head.get("bse_symbol") or head.get("bse_code") or head.get("isin")
    return f"{head.get('name')} ({sym})"


def _table(header: list[str], rows: list[list[str]]) -> str:
    return "\n".join(" | ".join(r) for r in [header, *rows])


def snapshot(isin: str, head: dict | None = None) -> dict | None:
    head = head or company.header(isin)
    if not head:
        return None
    lines = [f"{_name(head)}: snapshot. Prices are {head.get('freshness', 'end-of-day')}: {head.get('as_of_label') or 'no price loaded'}."]
    if head.get("sector") or head.get("industry"):
        lines.append(f"Sector: {head.get('sector') or '—'}; industry: {head.get('industry') or '—'}.")

    def mv(key: str, label: str, unit: str, suffix: str = "") -> None:
        m = head.get(key) or {}
        if m.get("v") is not None:
            lines.append(f"{label}: {fmt(m['v'], unit)}{suffix}")

    mv("price", "Last close (Rs)", "INR")
    mv("change_pct", "Change on the day (%)", "pct")
    mv("market_cap", "Market cap (Rs crore)", "INR_CR")
    mv("enterprise_value", "Enterprise value (Rs crore)", "INR_CR")
    mv("high_52w", "52-week high (Rs)", "INR")
    mv("low_52w", "52-week low (Rs)", "INR")
    names = {"pe": "P/E", "pb": "P/B", "roce": "ROCE %", "roe": "ROE %", "debt_to_equity": "Debt to equity", "dividend_yield": "Dividend yield %",
             "bvps": "Book value per share Rs", "opm": "OPM %", "sales_growth": "Sales growth %", "profit_growth": "Profit growth %", "roa": "ROA %", "nim": "NIM %",
             "gnpa_pct": "Gross NPA %", "nnpa_pct": "Net NPA %", "eps": "EPS Rs", "book_value": "Book value per share Rs",
             "ev_ebitda": "EV/EBITDA", "peg": "PEG"}
    for key, m in (head.get("key_ratios") or {}).items():
        if isinstance(m, dict) and m.get("v") is not None:
            basis = f", {BASIS.get(m.get('basis') or '', '')}" if m.get("basis") else ""
            lines.append(f"{names.get(key, key)}: {fmt(m['v'], m.get('unit') or 'x')} ({m.get('period') or 'latest'}{basis})")
    if len(lines) <= 2:
        return None
    src = head.get("fundamentals_source") or "no statements loaded"
    lines.append(f"Fundamentals source: {src} ({head.get('fundamentals_status') or 'n/a'}).")
    return {"kind": "data", "label": f"{_name(head)}: snapshot and key ratios", "text": "\n".join(lines),
            "link": {"path": f"/company/{isin}", "tab": "overview"}, "isin": isin}


def _statement_rows(fin: dict, wanted: list[tuple[str, str]]) -> list[tuple[str, dict]]:
    found = []
    for st in fin.get("statements", []):
        by_key = {r.get("key"): r for r in st["rows"]}
        for key, label in wanted:
            if key in by_key and any(v is not None for v in by_key[key]["values"]):
                found.append((label, by_key[key]))
    return found


def annual_table(isin: str, head: dict | None = None, years: int = 10) -> dict | None:
    head = head or company.header(isin) or {}
    fin = company.financials(isin, None, "annual")
    if not fin.get("available"):
        return None
    periods = fin["periods"][-years:]
    offset = len(fin["periods"]) - len(periods)
    rows = _statement_rows(fin, ANNUAL_ROWS + BS_ROWS + CF_ROWS)
    rat = company.ratios_view(isin, fin["basis"])
    ratio_rows: list[tuple[str, list]] = []
    if rat.get("available"):
        hist = rat["history"]
        idx = {p["period_end"]: i for i, p in enumerate(hist["periods"])}
        for r in hist["rows"]:
            key = r.get("id") or r.get("key")
            if key in RATIO_ROWS and key not in ("opm",):
                ratio_rows.append((f"{r['name']}{' %' if r.get('unit') == 'pct' else ''}",
                                   [r["values"][idx[p["period_end"]]] if p["period_end"] in idx else None for p in periods]))
    header = ["Year", *[label for label, _ in rows], *[label for label, _ in ratio_rows]]
    body = []
    for j, p in enumerate(periods):
        line = [p["fiscal"]]
        line += [fmt(r["values"][offset + j], r["unit"]) for _, r in rows]
        line += [fmt(vals[j], "pct") for _, vals in ratio_rows]
        body.append(line)
    growth = []
    sales = next((r for label, r in rows if label in ("Sales", "Interest earned")), None)
    profit = next((r for label, r in rows if label == "Net profit"), None)
    sales_label = next((label for label, r in rows if r is sales), "Sales")
    for label, r in ((sales_label, sales), ("Net profit", profit)):
        if r and r.get("yoy"):
            yo = r["yoy"][offset:]
            pairs = [f"{p['fiscal']} {fmt(v, 'pct')}%" for p, v in zip(periods, yo, strict=False) if v is not None]
            if pairs:
                growth.append(f"{label} growth over the previous year: " + ", ".join(pairs) + ".")
        if r and r.get("cagr"):
            cg = [f"{n}-year {fmt(v, 'pct')}%" for n, v in r["cagr"].items() if v is not None]
            if cg:
                growth.append(f"{label} compound annual growth to {periods[-1]['fiscal']}: " + ", ".join(cg) + ".")
    basis = BASIS.get(fin["basis"], fin["basis"])
    text = (f"{_name(head)}: annual figures, {basis}, amounts in Rs crore (EPS in Rs; % and ratios as marked). "
            f"'—' means not available. FY26 is the year ended March 2026.\n" + _table(header, body) + ("\n" + "\n".join(growth) if growth else "")
            + f"\nSource: {fin.get('source')} ({fin.get('status')}).")
    return {"kind": "data", "label": f"{_name(head)}: annual financials, {basis} ({periods[0]['fiscal']} to {periods[-1]['fiscal']})",
            "text": text, "link": {"path": f"/company/{isin}", "tab": "financials"}, "isin": isin}


def quarterly_table(isin: str, head: dict | None = None, quarters: int = 8) -> dict | None:
    head = head or company.header(isin) or {}
    fin = company.financials(isin, None, "quarterly")
    if not fin.get("available"):
        return None
    periods = fin["periods"][-quarters:]
    offset = len(fin["periods"]) - len(periods)
    rows = _statement_rows(fin, ANNUAL_ROWS)
    header = ["Quarter", "Ended", *[label for label, _ in rows]]
    extra = [(f"{label} growth over the same quarter last year %", r) for label, r in rows
             if label in ("Sales", "Net profit", "Interest earned") and r.get("yoy")]
    header += [label for label, _ in extra]
    body = []
    for j, p in enumerate(periods):
        line = [p["fiscal"], p["label"]] + [fmt(r["values"][offset + j], r["unit"]) for _, r in rows]
        line += [fmt(r["yoy"][offset + j], "pct") for _, r in extra]
        body.append(line)
    basis = BASIS.get(fin["basis"], fin["basis"])
    text = (f"{_name(head)}: quarterly figures, {basis}, amounts in Rs crore (EPS in Rs). Q1 is April to June. '—' means not available.\n"
            + _table(header, body) + f"\nSource: {fin.get('source')} ({fin.get('status')}).")
    return {"kind": "data", "label": f"{_name(head)}: quarterly results, {basis} ({periods[0]['fiscal']} to {periods[-1]['fiscal']})",
            "text": text, "link": {"path": f"/company/{isin}", "tab": "financials"}, "isin": isin}


def shareholding_table(isin: str, head: dict | None = None) -> dict | None:
    head = head or company.header(isin) or {}
    sh = ownership.shareholding(isin, quarters=8)
    if not sh.get("available"):
        return None
    labels = [q.get("label") or str(q.get("period_end")) for q in sh.get("quarters") or []]
    rows = [[r["label"], *[fmt(v, "pct") for v in r["values"]]] for r in sh.get("rows", []) if r.get("indent", 0) <= 1]
    if not rows:
        return None
    text = f"{_name(head)}: shareholding pattern, % of shares, by quarter.\n" + _table(["Holder", *labels], rows)
    pledge = [p for p in sh.get("pledge", []) if p.get("pledged_pct_promoter") is not None]
    if pledge:
        last = pledge[-1]
        text += (f"\nPromoter shares pledged or encumbered: {fmt(last['pledged_pct_promoter'], 'pct')}% of the promoters' holding "
                 f"(as of {last.get('label') or last.get('as_of')}).")
    text += "\nSource: NSE shareholding filings."
    return {"kind": "data", "label": f"{_name(head)}: shareholding pattern", "text": text,
            "link": {"path": f"/company/{isin}", "tab": "shareholding"}, "isin": isin}


def scores_and_flags(isin: str, head: dict | None = None) -> dict | None:
    head = head or company.header(isin) or {}
    sc = score_service.scorecard(isin)
    if not sc.get("available"):
        return None
    lines = [f"{_name(head)}: Market Lens scorecard (our own transparent model; each pillar is 0 to 10 against peers in "
             f"{sc.get('peer_industry') or 'its industry'}) and red flags."]
    for p in sc.get("pillars", []):
        if p.get("score") is not None:
            lines.append(f"Pillar {p.get('title') or p.get('key')}: {fmt(p['score'], 'x')} out of 10.")
    comp = sc.get("composite") or {}
    if comp.get("score") is not None:
        lines.append(f"Composite score: {fmt(comp['score'], 'x')} out of 100.")
    models = sc.get("models") or {}
    for m in (models.values() if isinstance(models, dict) else []):
        if not isinstance(m, dict) or m.get("score") is None:
            continue
        tail = f" out of {m['max']}" if m.get("max") else ""
        zone = f" ({m['zone']} zone)" if m.get("zone") else ""
        lines.append(f"{m.get('name') or m.get('id')}: {fmt(m['score'], 'x')}{tail}{zone}. {m.get('meaning') or ''} [{m.get('period') or ''}]")
    flags = [f for f in (sc.get("flags") or []) if isinstance(f, dict)]
    fired = [f for f in flags if f.get("triggered") is True]
    for f in fired:
        lines.append(f"Red flag ({f.get('severity', 'flag')}): {f.get('title')}. {f.get('why') or ''} [{f.get('period') or ''}]")
    checked = [f for f in flags if f.get("triggered") is not None]
    if checked and not fired:
        lines.append(f"No red flag fired among the {len(checked)} checks that could be run.")
    unchecked = [str(f["title"]) for f in flags if f.get("triggered") is None and f.get("title")]
    if unchecked:
        lines.append("Checks that could not be run (the data they need is not loaded): " + "; ".join(unchecked) + ".")
    fz = sc.get("forensics") or {}
    if isinstance(fz, dict) and fz.get("score") is not None:
        lines.append(f"Forensics score: {fmt(fz['score'], 'x')} out of 100.")
    if len(lines) <= 1:
        return None
    return {"kind": "data", "label": f"{_name(head)}: scorecard and red flags", "text": "\n".join(lines),
            "link": {"path": f"/company/{isin}", "tab": "scorecard"}, "isin": isin}


def pros_cons(isin: str, head: dict | None = None) -> dict | None:
    head = head or company.header(isin) or {}
    pc = overview_service.pros_cons(isin)
    if not pc.get("available") or not (pc.get("pros") or pc.get("cons")):
        return None
    lines = [f"{_name(head)}: points from fixed rules applied to the reported figures ({BASIS.get(pc.get('basis') or '', '')})."]
    for kind, label in (("pros", "Positive"), ("cons", "Negative")):
        for item in pc.get(kind, []):
            lines.append(f"{label}: {item['text']} (rule: {item['rule']}; {item.get('period') or ''})")
    return {"kind": "data", "label": f"{_name(head)}: rule-based pros and cons", "text": "\n".join(lines),
            "link": {"path": f"/company/{isin}", "tab": "overview"}, "isin": isin}


WANTS = {
    "quarterly": r"quarter|qoq|q[1-4]\b|latest result|recent result|last result|this year so far",
    "shareholding": r"sharehold|promoter|pledge|fii|dii|mutual fund|institution|ownership|stake",
    "scores": r"red flag|risk|score|quality|forensic|piotroski|altman|beneish|concern|weak|swot|threat|strength",
}


def for_company(isin: str, question: str = "", everything: bool = False) -> list[dict]:
    """The data sources worth giving the model for a question about one company."""
    import re

    head = company.header(isin)
    if not head:
        return []
    q = question.lower()
    out = [snapshot(isin, head), annual_table(isin, head)]
    if everything or re.search(WANTS["quarterly"], q):
        out.append(quarterly_table(isin, head))
    if everything or re.search(WANTS["shareholding"], q):
        out.append(shareholding_table(isin, head))
    if everything or re.search(WANTS["scores"], q):
        out.append(scores_and_flags(isin, head))
        out.append(pros_cons(isin, head))
    return [s for s in out if s]
