"""Query language: precedence, look-backs, custom ratios, error messages, and SQL-injection attempts."""
import pandas as pd
import pytest

from marketlens.screener import fields as F
from marketlens.screener import presets
from marketlens.screener.lang import QueryError, compile_expression, compile_query


def test_spec_example_compiles_to_parameterised_sql():
    c = compile_query("Market Cap > 500 AND (ROCE > 20 OR ROE > 18) AND Sales growth 3Years > 15 AND Debt to equity < 0.5")
    assert c.params == [500.0, 20.0, 18.0, 15.0, 0.5]
    assert c.fields == ["market_cap", "roce", "roe", "sales_growth_3y", "debt_to_equity"]
    assert "500" not in c.where and "?" in c.where            # literals are bound, never inlined


def test_and_binds_tighter_than_or():
    c = compile_query("ROE > 10 OR ROCE > 10 AND P/E < 5")
    assert c.where == '(("roe" > CAST(? AS DOUBLE)) OR (("roce" > CAST(? AS DOUBLE)) AND ("pe" < CAST(? AS DOUBLE))))'
    c = compile_query("(ROE > 10 OR ROCE > 10) AND P/E < 5")
    assert c.where.startswith('((("roe"')


def test_arithmetic_precedence_and_safe_division():
    c = compile_query("Sales + Profit after tax * 2 > 100")
    assert c.where == '(("sales" + ("pat" * CAST(? AS DOUBLE))) > CAST(? AS DOUBLE))'
    c = compile_query("Profit after tax / Sales > 0.1")
    assert "NULLIF" in c.where                                  # a zero denominator gives no match, not an error
    c = compile_query("-ROE < -10")
    assert c.where == '((-"roe") < (-CAST(? AS DOUBLE)))'


@pytest.mark.parametrize("text,key", [
    ("Sales growth 3Years > 15", "sales_growth_3y"),
    ("sales growth 3 years > 15", "sales_growth_3y"),
    ("OPM 5Year > 15", "opm_5y"),
    ("Profit after tax last year > 100", "pat_last_year"),
    ("Sales latest quarter > 100", "sales_latest_quarter"),
    ("Sales preceding quarter > 100", "sales_preceding_quarter"),
    ("Net profit preceding year quarter > 10", "pat_preceding_year_quarter"),
    ("ROCE 10Years > 15", "roce_10y"),
    ("pe < 15", "pe"), ("P/E < 15", "pe"), ("Price to earning < 15", "pe"),
    ("EV/EBITDA < 8", "ev_ebitda"), ("Delivery % 1week > 50", "delivery_1w"), ("52w High > 100", "high_52w"),
    ("RS Rank > 80", "rs_rank"), ("DMA 200 > 100", "dma_200"), ("200 DMA > 100", "dma_200"),
])
def test_field_names_and_lookbacks(text, key):
    assert compile_query(text).fields == [key]


def test_numbers_with_commas_and_percent_signs():
    assert compile_query("Market Cap > 15,000").params == [15000.0]
    assert compile_query("ROCE > 20%").params == [20.0]
    assert compile_query("Debt to equity < .5").params == [0.5]


def test_text_fields_and_not():
    c = compile_query("Sector = 'Energy' AND NOT (ROE < 10)")
    assert c.params == ["Energy", 10.0] and "lower(" in c.where


def test_custom_ratios_expand_and_detect_cycles():
    custom = {"Price to sales mine": "Market Cap / Sales", "Twice": "Price to sales mine * 2"}
    c = compile_query("Twice < 4", custom)
    assert c.fields == ["market_cap", "sales"] and c.params == [2.0, 4.0]
    with pytest.raises(QueryError, match="refers to itself"):
        compile_query("Loop > 1", {"Loop": "Loop + 1"})
    with pytest.raises(QueryError, match="number"):
        compile_expression("ROE > 5")
    assert compile_expression("Market Cap / Sales").fields == ["market_cap", "sales"]


@pytest.mark.parametrize("text,fragment", [
    ("ROCEE > 20", "Did you mean"),
    ("ROCE", "not a condition"),
    ("ROCE > ", "ends too early"),
    ("(ROCE > 20", "closing bracket"),
    ("ROCE > 20 ROE > 10", "forget AND or OR"),
    ("Sector > 5", "quoted text"),
    ("5 > 3 > 1", "Chain conditions"),
    ("ROCE > 20 AND", "ends too early"),
    ("", "Type a condition"),
    ("ROE + (ROCE > 5) > 1", "Arithmetic"),
])
def test_clear_error_messages(text, fragment):
    with pytest.raises(QueryError) as err:
        compile_query(text)
    assert fragment in err.value.message
    assert err.value.to_dict()["message"]


INJECTIONS = [
    "ROCE > 20; DROP TABLE securities",
    "ROCE > 20 UNION SELECT * FROM securities",
    "ROCE > 20 OR 1=1 --",
    "\"; DELETE FROM price_bars; --",
    "symbol = 'A'; SELECT 1",
    "ROCE > (SELECT max(roce) FROM screener_snapshot)",
    "ROCE > 20 /* comment */",
    "read_csv('/etc/passwd') > 1",
    "ROCE > 20 AND name = 'x' ) OR ( 1 = 1",
    "`roce` > 20",
    "ROCE > 20\x00",
]


@pytest.mark.parametrize("text", INJECTIONS)
def test_injection_attempts_are_rejected(text):
    with pytest.raises(QueryError):
        compile_query(text)


def test_quoted_text_is_always_a_bound_parameter():
    hostile = "x'); DROP TABLE securities; --"
    c = compile_query(f'Name = "{hostile}"')
    assert c.params == [hostile]
    assert "DROP" not in c.where and c.where == '(lower("name") = lower(CAST(? AS VARCHAR)))'


def test_only_registry_identifiers_reach_sql():
    import re

    for query in [p["query"] for p in presets.all_presets()] + ["Market Cap / Sales > 1 AND Sector = 'x'"]:
        c = compile_query(query)
        idents = set(re.findall(r'"([^"]+)"', c.where))
        assert idents <= set(F.FIELDS), idents


def test_every_preset_is_valid():
    names = set()
    for p in presets.all_presets():
        compile_query(p["query"])
        assert p["name"] not in names
        names.add(p["name"])
    cats = {p["category"] for p in presets.all_presets()}
    assert {"Growth", "Value", "Quality", "Momentum", "Risk", "PEAD"} <= cats


def test_over_long_and_over_nested_queries_are_refused():
    with pytest.raises(QueryError, match="too long"):
        compile_query("ROE > 1 AND " * 500 + "ROE > 1")
    with pytest.raises(QueryError, match="nested"):
        compile_query("(" * 80 + "ROE > 1" + ")" * 80)


def _snapshot(rows: list[dict]) -> None:
    from marketlens.services import snapshot

    df = pd.DataFrame(rows)
    for key, f in F.FIELDS.items():
        if key not in df.columns:
            df[key] = float("nan") if f.kind == "number" else None
    df["instrument"] = "equity"
    snapshot.write_table(df)


def test_engine_runs_and_missing_data_never_matches(fresh_db):
    from marketlens.screener import engine

    _snapshot([
        {"isin": "INE000A01011", "symbol": "GOOD", "name": "Good Ltd", "roce": 30.0, "debt_to_equity": 0.1, "market_cap": 900.0},
        {"isin": "INE000B01019", "symbol": "DEBT", "name": "Debt Ltd", "roce": 30.0, "debt_to_equity": 2.0, "market_cap": 500.0},
        {"isin": "INE000C01017", "symbol": "NODATA", "name": "No Data Ltd", "roce": None, "debt_to_equity": None, "market_cap": 100.0},
    ])
    res = engine.run("ROCE > 20 AND Debt to equity < 0.5")
    assert [r["symbol"] for r in res["rows"]] == ["GOOD"] and res["total"] == 1
    # A company with no fundamentals matches neither a condition nor its negation.
    assert [r["symbol"] for r in engine.run("NOT (ROCE > 20)")["rows"]] == []
    assert {r["symbol"] for r in engine.run("Market Cap > 0")["rows"]} == {"GOOD", "DEBT", "NODATA"}
    nodata = next(r for r in engine.run("Market Cap > 0")["rows"] if r["symbol"] == "NODATA")
    assert nodata["roce"] is None                                # null, never 0
    res = engine.run("Market Cap > 0", sort="market_cap", descending=False, limit=2)
    assert [r["symbol"] for r in res["rows"]] == ["NODATA", "DEBT"] and res["total"] == 3
    assert engine.validate("ROCEE > 1")["ok"] is False
