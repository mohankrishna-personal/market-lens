"""Data-quality checks shown on the Data Management screen: gaps, duplicates, stale prices,
inconsistent periods, suspicious ratios, unexplained price jumps and unparsed actions."""
from __future__ import annotations

from datetime import date, timedelta

from ..db import duck


def _check(key: str, title: str, count: int, detail: str, sample: list[dict], warn_at: int = 1, issue_at: int | None = None) -> dict:
    severity = "ok"
    if count >= warn_at:
        severity = "warn"
    if issue_at is not None and count >= issue_at:
        severity = "issue"
    for row in sample:
        for k, v in list(row.items()):
            if isinstance(v, date):
                row[k] = v.isoformat()
    return {"key": key, "title": title, "severity": severity, "count": count, "detail": detail, "sample": sample[:10]}


def run_checks() -> list[dict]:
    checks: list[dict] = []
    span = duck.one("SELECT min(date) AS d0, max(date) AS d1, count(DISTINCT date) AS n FROM price_bars WHERE exchange = 'NSE'")
    if not span or span["d0"] is None:
        return [_check("no_data", "No price data loaded yet", 1, "Run the end-of-day update from the Jobs panel.", [], 1, 1)]
    d0, d1 = span["d0"], span["d1"]

    # 1. Gaps: weekdays inside the loaded range that were never fetched (holidays are recorded as 'missing').
    loaded = {r["date"] for r in duck.rows("SELECT DISTINCT date FROM price_bars WHERE exchange = 'NSE'")}
    known_missing = {date.fromisoformat(r["key"]) for r in duck.rows(
        "SELECT key FROM ingest_files WHERE source = 'nse_day' AND status = 'missing'")}
    gaps = []
    day = d0
    while day <= d1:
        if day.weekday() < 5 and day not in loaded and day not in known_missing:
            gaps.append({"date": day})
        day += timedelta(days=1)
    checks.append(_check("gaps", "Trading days not yet loaded", len(gaps),
                         f"Weekdays between {d0} and {d1} with no NSE bars and no record of a market holiday. "
                         "Run 'Backfill price history' to fetch them.", gaps[-10:], 1, 30))

    # 2. Duplicates: one symbol mapped to two ISINs on the same day.
    dup = duck.rows(
        "SELECT exchange, symbol, date, count(DISTINCT isin) AS isins FROM price_bars WHERE date >= ? "
        "GROUP BY ALL HAVING count(DISTINCT isin) > 1 ORDER BY date DESC LIMIT 10", [d1 - timedelta(days=400)])
    checks.append(_check("duplicates", "Symbols carrying two ISINs on one day", len(dup),
                         "Should be zero; a non-zero count points to an ISIN change that was not linked.", dup, 1, 1))

    # 3. Stale prices: active securities that have stopped trading recently.
    stale = duck.rows(
        "SELECT s.nse_symbol AS symbol, s.name, max(p.date) AS last_bar FROM securities s JOIN price_bars p USING (isin) "
        "WHERE s.status = 'active' AND s.nse_symbol IS NOT NULL AND p.exchange = 'NSE' GROUP BY ALL "
        "HAVING max(p.date) < ? AND max(p.date) >= ? ORDER BY last_bar DESC", [d1 - timedelta(days=7), d1 - timedelta(days=30)])
    checks.append(_check("stale", "Securities with no trade in the last week", len(stale),
                         "Usually suspensions or very illiquid names; their latest price is older than the market date.", stale, 1))

    # 4. Inconsistent periods in fundamentals.
    odd = duck.rows(
        "SELECT isin, period_type, period_end, source, count(*) AS facts FROM fundamentals "
        "WHERE period_end <> last_day(period_end) OR (period_type = 'Q' AND \"months\" <> 3) OR (period_type = 'A' AND \"months\" <> 12) "
        "GROUP BY ALL ORDER BY period_end DESC LIMIT 10")
    odd_n = duck.scalar(
        "SELECT count(*) FROM (SELECT DISTINCT isin, period_type, period_end, source FROM fundamentals "
        "WHERE period_end <> last_day(period_end) OR (period_type = 'Q' AND \"months\" <> 3) OR (period_type = 'A' AND \"months\" <> 12))") or 0
    checks.append(_check("periods", "Financial periods that are not a clean quarter or year", odd_n,
                         "Period ends that are not a month-end, or period lengths other than 3 or 12 months.", odd, 1))
    holes = duck.rows(
        "WITH a AS (SELECT DISTINCT isin, basis, year(period_end) AS y FROM fundamentals WHERE period_type = 'A') "
        "SELECT isin, basis, min(y) AS first_year, max(y) AS last_year, count(*) AS years_present FROM a GROUP BY ALL "
        "HAVING max(y) - min(y) + 1 > count(*) LIMIT 10")
    holes_n = duck.scalar(
        "WITH a AS (SELECT DISTINCT isin, basis, year(period_end) AS y FROM fundamentals WHERE period_type = 'A') "
        "SELECT count(*) FROM (SELECT isin, basis FROM a GROUP BY ALL HAVING max(y) - min(y) + 1 > count(*))") or 0
    checks.append(_check("year_holes", "Companies with a missing year inside their annual history", holes_n,
                         "Growth rates that span the missing year are left blank.", holes, 1))

    # 5. Suspicious ratios in the latest snapshot.
    has_snapshot = duck.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = 'screener_snapshot'")
    if has_snapshot:
        cond = ("pe > 1000 OR abs(roe) > 200 OR abs(opm) > 150 OR debt_to_equity > 25 OR sales < 0 OR abs(roce) > 300 "
                "OR ev_ebitda > 1000")
        sus = duck.rows(f"SELECT symbol, name, pe, roe, roce, opm, debt_to_equity, fund_source FROM screener_snapshot WHERE {cond} "
                        f"ORDER BY market_cap DESC NULLS LAST LIMIT 10")
        sus_n = duck.scalar(f"SELECT count(*) FROM screener_snapshot WHERE {cond}") or 0
        checks.append(_check("ratios", "Ratios that look implausible", sus_n,
                             "Extreme values usually mean a tiny denominator or a source error. Check the company's statements "
                             "before trusting screens that rely on these.", sus, 1))

    # 6. Large one-day moves with no matching corporate action (possible unrecorded split or bonus).
    jumps = duck.rows(
        "WITH b AS (SELECT isin, symbol, date, close, lag(close) OVER (PARTITION BY isin ORDER BY date) AS prior, "
        "lag(date) OVER (PARTITION BY isin ORDER BY date) AS prior_date FROM price_bars WHERE exchange = 'NSE' AND date >= ? "
        "AND series IN ('EQ', 'BE')) "
        "SELECT b.symbol, b.date, b.prior AS prior_close, b.close, round((b.close / b.prior - 1) * 100, 1) AS change_pct "
        "FROM b WHERE b.prior > 0 AND b.close / b.prior < 0.62 AND b.date - b.prior_date <= 5 "
        "AND NOT EXISTS (SELECT 1 FROM corporate_actions c WHERE c.isin = b.isin AND abs(c.ex_date - b.date) <= 3) "
        "ORDER BY b.date DESC LIMIT 10", [d1 - timedelta(days=730)])
    checks.append(_check("jumps", "Price falls over 38% in a day with no corporate action on record", len(jumps),
                         "May be an unrecorded split, bonus or demerger; adjusted charts for these names may show a false drop.",
                         jumps, 1))

    # 7. Splits/bonuses whose ratio could not be read from the exchange text.
    unparsed = duck.rows(
        "SELECT symbol, ex_date, purpose_raw FROM corporate_actions WHERE action_type IN ('split', 'bonus', 'consolidation') "
        "AND factor IS NULL ORDER BY ex_date DESC LIMIT 10")
    unparsed_n = duck.scalar("SELECT count(*) FROM corporate_actions WHERE action_type IN ('split', 'bonus', 'consolidation') AND factor IS NULL") or 0
    checks.append(_check("actions", "Splits or bonuses whose ratio could not be read", unparsed_n,
                         "These are not applied to adjusted prices until the ratio is corrected.", unparsed, 1, 1))

    # 8. Delivery coverage since 2020.
    cov = duck.one("SELECT count(*) AS n, count(deliv_pct) AS d FROM price_bars WHERE exchange = 'NSE' AND date >= DATE '2020-01-01' "
                   "AND series = 'EQ'")
    if cov and cov["n"]:
        pct = cov["d"] / cov["n"] * 100
        checks.append(_check("delivery", f"Delivery data present on {pct:.1f}% of NSE EQ bars since 2020", 0 if pct > 95 else 1,
                             "NSE publishes delivery in a separate file; days where it was unavailable show '—'.", [], 1))

    # Filings the exchange published that we held back (unscaled amounts, profit that contradicts EPS, ...).
    held = duck.rows(
        "SELECT r.symbol, r.period_end, r.basis, r.message FROM result_filings r WHERE r.status = 'rejected' AND r.xbrl_file IS NOT NULL "
        "ORDER BY r.period_end DESC LIMIT 10")
    held_n = duck.scalar("SELECT count(*) FROM result_filings WHERE status = 'rejected' AND xbrl_file IS NOT NULL") or 0
    checks.append(_check("filings_held", "Results filings held back for review", held_n,
                         "The filing could not be trusted as published; the reason is shown. Its period is missing, not guessed.", held, 1))

    # Inconsistent sources: the official filing and the fallback disagree on the same year's net profit.
    clash = duck.rows(
        "SELECT s.nse_symbol AS symbol, x.period_end, x.basis, CAST(x.value AS DOUBLE) AS filed, CAST(y.value AS DOUBLE) AS fallback "
        "FROM fundamentals x JOIN fundamentals y USING (isin, basis, period_type, period_end, line_item) "
        "LEFT JOIN securities s USING (isin) WHERE x.source = 'nse_xbrl' AND y.source = 'yahoo' AND x.line_item = 'pat' "
        "AND x.period_type = 'A' AND abs(x.value) > 1 AND abs(x.value - y.value) > 0.1 * abs(x.value) "
        "ORDER BY abs(x.value - y.value) / abs(x.value) DESC LIMIT 10")
    clash_n = duck.scalar(
        "SELECT count(*) FROM fundamentals x JOIN fundamentals y USING (isin, basis, period_type, period_end, line_item) "
        "WHERE x.source = 'nse_xbrl' AND y.source = 'yahoo' AND x.line_item = 'pat' AND x.period_type = 'A' "
        "AND abs(x.value) > 1 AND abs(x.value - y.value) > 0.1 * abs(x.value)") or 0
    checks.append(_check("source_clash", "Years where the filing and the Yahoo fallback differ by over 10% on net profit", clash_n,
                         "The official filing is the one shown. Yahoo does not say whether its figures are standalone or "
                         "consolidated, which explains most differences.", clash, 1))

    # Inconsistent periods: a quarter whose four-quarter sum strays from the filed annual figure.
    odd = duck.rows(
        "WITH q AS (SELECT isin, basis, fiscal_year, sum(CAST(value AS DOUBLE)) AS total, count(*) AS n FROM fundamentals_best "
        "           WHERE period_type = 'Q' AND line_item = 'revenue' AND fiscal_year IS NOT NULL GROUP BY ALL HAVING count(*) = 4), "
        "a AS (SELECT isin, basis, fiscal_year, CAST(value AS DOUBLE) AS annual FROM fundamentals_best "
        "      WHERE period_type = 'A' AND line_item = 'revenue' AND fiscal_year IS NOT NULL) "
        "SELECT s.nse_symbol AS symbol, q.basis, q.fiscal_year, round(q.total, 2) AS four_quarters, round(a.annual, 2) AS annual "
        "FROM q JOIN a USING (isin, basis, fiscal_year) LEFT JOIN securities s USING (isin) "
        "WHERE a.annual > 1 AND abs(q.total - a.annual) > 0.02 * a.annual ORDER BY abs(q.total - a.annual) / a.annual DESC LIMIT 10")
    checks.append(_check("quarters_vs_year", "Years whose four quarters do not add up to the annual sales (over 2% apart)", len(odd),
                         "Usually a restatement between quarters, or quarters and the year coming from different sources.", odd, 1))

    q = duck.scalar("SELECT count(*) FROM quarantine WHERE NOT resolved") or 0
    checks.append(_check("quarantine", "Rows held in quarantine", q, "Malformed rows that were not loaded. Review them below.", [], 1))
    rev = duck.scalar("SELECT count(*) FROM price_bar_revisions") or 0
    frev = duck.scalar("SELECT count(*) FROM fundamental_revisions") or 0
    checks.append({"key": "revisions", "title": "Stored values that later changed at the source", "severity": "ok",
                   "count": rev + frev, "detail": f"{rev} price fields and {frev} fundamental facts were revised; "
                   "each old and new value is kept in the revision log.", "sample": []})
    return checks
