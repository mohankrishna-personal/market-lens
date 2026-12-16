"""Shareholding pattern, promoter pledge and named holders for the company page and the screener."""
from __future__ import annotations

from datetime import date

from ..db import duck
from ..providers.xbrl import SHP_CATEGORIES

# Rows shown on the Shareholding tab, in order. (key, label, indent)
DISPLAY = [("promoter", "Promoters and promoter group", 0), ("fii", "Foreign institutions (FPI/FII)", 0),
           ("dii", "Domestic institutions", 0), ("mutual_funds", "of which mutual funds", 1),
           ("insurance", "of which insurance companies", 1), ("government", "Government", 0),
           ("non_institutions", "Non-institutions (individuals, companies, others)", 0),
           ("retail", "Individuals holding up to Rs 2 lakh", 1), ("hni", "Individuals holding above Rs 2 lakh", 1),
           ("bodies_corporate", "Bodies corporate", 1), ("nri", "Non-resident Indians", 1),
           ("public", "Public (all non-promoter holders)", 0),
           ("non_promoter_non_public", "Shares behind depository receipts / employee trusts", 0)]
SOURCE_RANK = {"nse_shp_xbrl": 2, "nse_shp_listing": 1}


def _label(d: date) -> str:
    return d.strftime("%b %Y")


def _best(isin: str) -> dict[date, dict[str, dict]]:
    """period_end -> category -> row, preferring the full XBRL pattern over the listing summary."""
    out: dict[date, dict[str, dict]] = {}
    for r in duck.rows("SELECT period_end, category, source, holders, shares, pct, filed_at, source_ref FROM shareholding WHERE isin = ?", [isin]):
        slot = out.setdefault(r["period_end"], {})
        old = slot.get(r["category"])
        if old is None or SOURCE_RANK.get(r["source"], 0) > SOURCE_RANK.get(old["source"], 0):
            slot[r["category"]] = r
    return out


def pledge_series(isin: str) -> list[dict]:
    """One row per date, preferring the exchange's pledge disclosure over the pattern file."""
    rows = duck.rows("SELECT as_of, source, promoter_pct, pledged_shares, pledged_pct_promoter, pledged_pct_total, "
                     "demat_pledged_shares, demat_pledged_pct, broadcast_at "
                     "FROM promoter_pledge WHERE isin = ? ORDER BY as_of, CASE source WHEN 'nse_pledge' THEN 1 ELSE 0 END", [isin])
    by: dict[date, dict] = {}
    for r in rows:
        by[r["as_of"]] = r
    return [by[d] for d in sorted(by)]


def shareholding(isin: str, quarters: int = 16) -> dict:
    data = _best(isin)
    if not data:
        return {"available": False, "reason": "No shareholding pattern is loaded for this company yet. Press Refresh to fetch it from NSE."}
    dates = sorted(data)[-quarters:]
    detailed = [d for d in dates if any(r["source"] == "nse_shp_xbrl" for r in data[d].values())]
    rows = []
    for key, label, indent in DISPLAY:
        vals = [(data[d].get(key) or {}).get("pct") for d in dates]
        if all(v is None for v in vals):
            continue
        holders = [(data[d].get(key) or {}).get("holders") for d in dates]
        change = None
        if len(vals) >= 2 and vals[-1] is not None and vals[-2] is not None:
            change = vals[-1] - vals[-2]
        change_1y = vals[-1] - vals[-5] if len(vals) >= 5 and vals[-1] is not None and vals[-5] is not None else None
        rows.append({"key": key, "label": label, "indent": indent, "values": vals, "holders": holders,
                     "change_qoq": change, "change_1y": change_1y})
    pledge = pledge_series(isin)
    # The pattern filing is the authority on how much the promoters hold; the pledge disclosure's own
    # copy of that figure can lag (it still showed a promoter stake for a bank that no longer has one).
    for point in pledge:
        filed = (data.get(point["as_of"]) or {}).get("promoter")
        if filed and filed.get("pct") is not None:
            point["promoter_pct"] = filed["pct"]
    latest = dates[-1]
    prev = dates[-2] if len(dates) > 1 else None
    named_now = duck.rows("SELECT holder_group, name, shares, pct FROM named_holders WHERE isin = ? AND period_end = ? ORDER BY shares DESC", [isin, latest])
    named_prev = {(r["holder_group"], r["name"].upper()): r for r in duck.rows(
        "SELECT holder_group, name, shares, pct FROM named_holders WHERE isin = ? AND period_end = ?", [isin, prev])} if prev else {}
    prev_detailed = prev in detailed if prev else False
    named = []
    for r in named_now:
        before = named_prev.get((r["holder_group"], r["name"].upper()))
        named.append({"group": r["holder_group"], "name": r["name"], "shares": r["shares"], "pct": r["pct"],
                      "prev_pct": before["pct"] if before else None,
                      "change": (r["pct"] - before["pct"]) if before and r["pct"] is not None and before["pct"] is not None else None,
                      "new": prev_detailed and before is None and r["holder_group"] == "public"})
    exited = [{"group": g, "name": r["name"], "prev_pct": r["pct"]} for (g, _), r in named_prev.items()
              if g == "public" and not any(n["name"].upper() == r["name"].upper() and n["group"] == g for n in named)] if prev_detailed else []
    total_holders = [(data[d].get("total") or {}).get("holders") for d in dates]
    total_shares = [(data[d].get("total") or {}).get("shares") for d in dates]
    filed = data[latest].get("promoter") or data[latest].get("public") or {}
    return {
        "available": True, "isin": isin,
        "quarters": [{"period_end": d.isoformat(), "label": _label(d), "detailed": d in detailed} for d in dates],
        "rows": rows, "total_holders": total_holders, "total_shares": total_shares,
        "pledge": [{"as_of": p["as_of"].isoformat(), "label": _label(p["as_of"]), "promoter_pct": p["promoter_pct"],
                    "pledged_shares": p["pledged_shares"], "pledged_pct_promoter": p["pledged_pct_promoter"],
                    "pledged_pct_total": p["pledged_pct_total"], "demat_pledged_shares": p["demat_pledged_shares"],
                    "demat_pledged_pct": p["demat_pledged_pct"],
                    "source": "NSE pledge disclosure" if p["source"] == "nse_pledge" else "Shareholding pattern filing"} for p in pledge],
        "named": named, "named_exited": exited, "named_as_of": latest.isoformat(), "named_prev": prev.isoformat() if prev else None,
        "latest_filed_at": filed["filed_at"].isoformat() + "+05:30" if filed.get("filed_at") else None,
        "source": "NSE shareholding pattern filings (XBRL)" if detailed else "NSE shareholding listing (promoter and public only)",
        "status": "reported",
        "notes": [n for n in [
            "Quarters marked with a dot have the full category breakdown; earlier ones show promoter and public only "
            "(the exchange listing). Press Refresh to load more detail." if len(detailed) < len(dates) else None,
            "Named public holders are those the filing lists individually (holding 1% or more).",
            "Pledge figures are promoter shares pledged or otherwise encumbered. 'Pledged in depository' counts shares pledged "
            "by any holder (for example as broker margin) and is shown separately.",
            "Insider (PIT) and takeover-code (SAST) disclosures appear under Filings & news; bulk and block deals arrive in Phase 4.",
        ] if n],
        "category_help": {k: v[0] for k, v in SHP_CATEGORIES.items()},
    }


def latest_for_all(as_of: date | None = None) -> dict[str, dict]:
    """isin -> latest ownership figures, for the screener snapshot. With `as_of`, the latest pattern published by
    that day (its filing time; 30 days after the quarter when the filing time is not known)."""
    out: dict[str, dict] = {}
    pit = " WHERE COALESCE(CAST(filed_at AS DATE), period_end + INTERVAL 30 DAY) <= ?" if as_of is not None else ""
    rows = duck.rows(
        "WITH ranked AS (SELECT isin, period_end, category, pct, row_number() OVER (PARTITION BY isin, period_end, category "
        f"ORDER BY CASE source WHEN 'nse_shp_xbrl' THEN 0 ELSE 1 END) rn FROM shareholding{pit}), "
        "latest AS (SELECT isin, max(period_end) AS d FROM ranked GROUP BY isin), "
        "prev AS (SELECT r.isin, max(r.period_end) AS d FROM ranked r JOIN latest l USING (isin) WHERE r.period_end < l.d GROUP BY r.isin) "
        "SELECT r.isin, r.category, r.pct, r.period_end = l.d AS is_latest, r.period_end FROM ranked r JOIN latest l USING (isin) "
        "LEFT JOIN prev p USING (isin) WHERE r.rn = 1 AND (r.period_end = l.d OR r.period_end = p.d) "
        "AND r.category IN ('promoter', 'fii', 'dii', 'public', 'mutual_funds')", [as_of] if as_of is not None else [])
    prev: dict[str, dict] = {}
    for r in rows:
        target = out if r["is_latest"] else prev
        target.setdefault(r["isin"], {})[r["category"]] = r["pct"]
        if r["is_latest"]:
            out[r["isin"]]["as_of"] = r["period_end"]
    for isin, cur in out.items():
        before = prev.get(isin, {})
        for cat in ("promoter", "fii", "dii"):
            if cur.get(cat) is not None and before.get(cat) is not None:
                cur[f"{cat}_change"] = cur[cat] - before[cat]
    pledge_pit = " WHERE COALESCE(CAST(broadcast_at AS DATE), as_of + INTERVAL 30 DAY) <= ?" if as_of is not None else ""
    for r in duck.rows(f"SELECT isin, arg_max(pledged_pct_promoter, as_of) AS pledged FROM promoter_pledge{pledge_pit} GROUP BY isin",
                       [as_of] if as_of is not None else []):
        out.setdefault(r["isin"], {})["pledged"] = r["pledged"]
    return out
