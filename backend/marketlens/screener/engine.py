"""Run compiled screens against `screener_snapshot`."""
from __future__ import annotations

import time
from datetime import date

from ..db import duck, sqlite
from . import fields as F
from .lang import QueryError, compile_expression, compile_query

BASE_COLUMNS = ["isin", "symbol", "name", "exchange", "instrument", "basis", "fund_status", "fund_source",
                "pl_period", "last_trade_date", "financial_kind"]
MAX_ROWS = 10000


def custom_ratios() -> dict[str, str]:
    return {r["name"]: r["expression"] for r in sqlite.query("SELECT name, expression FROM custom_ratios")}


def _column_list(requested: list[str] | None, used: list[str]) -> list[str]:
    cols: list[str] = []
    for key in [*(requested or F.DEFAULT_COLUMNS), *used]:
        if key in F.FIELDS and key not in cols and key not in ("symbol", "name"):
            cols.append(key)
    return cols


def run(query: str, columns: list[str] | None = None, sort: str | None = None, descending: bool = True,
        limit: int = 500, offset: int = 0, include: list[str] | None = None, table: str = "screener_snapshot",
        custom_columns: list[str] | None = None) -> dict:
    """Compile and execute. Returns rows plus the SQL shape (for transparency) and timing."""
    started = time.perf_counter()
    custom = custom_ratios()
    compiled = compile_query(query, custom)
    cols = _column_list(columns, compiled.fields)
    select = [f'"{c}"' for c in BASE_COLUMNS] + [f'"{c}"' for c in cols]
    params: list = []
    extra_names: list[str] = []
    for i, name in enumerate(custom_columns or []):
        if name in custom:
            expr = compile_expression(custom[name], custom)
            select.append(f"{expr.where} AS custom_{i}")
            params += expr.params
            extra_names.append(name)
    kinds = [k for k in (include or ["equity", "sme"]) if k in ("equity", "sme", "etf", "reit", "invit")]
    if not kinds:
        kinds = ["equity", "sme"]
    placeholders = ", ".join("?" for _ in kinds)
    sort_key = sort if sort in F.FIELDS else "market_cap"
    if table != "screener_snapshot" and not table.startswith("snap_"):
        raise QueryError("Internal error: unknown snapshot table.")
    limit = max(1, min(int(limit), MAX_ROWS))
    offset = max(0, int(offset))
    where = f"({compiled.where}) AND instrument IN ({placeholders})"
    count_params = [*compiled.params, *kinds]
    cur = duck.cursor()
    total = cur.execute(f"SELECT count(*) FROM {table} WHERE {where}", count_params).fetchall()[0][0]
    sql = (f"SELECT {', '.join(select)} FROM {table} WHERE {where} "
           f'ORDER BY "{sort_key}" {"DESC" if descending else "ASC"} NULLS LAST, symbol LIMIT ? OFFSET ?')
    cur.execute(sql, [*params, *count_params, limit, offset])
    names = [d[0] for d in cur.description]
    rows = []
    for rec in cur.fetchall():
        row = dict(zip(names, rec, strict=True))
        for i, name in enumerate(extra_names):
            row[f"custom:{name}"] = row.pop(f"custom_{i}")
        if isinstance(row.get("last_trade_date"), date):
            row["last_trade_date"] = row["last_trade_date"].isoformat()
        rows.append(row)
    # How many securities in the universe have a value for each field the query uses (missing never matches).
    used = [k for k in compiled.fields if k in F.FIELDS and F.FIELDS[k].kind == "number"]
    coverage = []
    if used:
        counts = cur.execute("SELECT count(*) AS n, " + ", ".join(f'count("{k}")' for k in used) +
                             f" FROM {table} WHERE instrument IN ({placeholders})", kinds).fetchall()[0]
        coverage = [{"key": k, "name": F.FIELDS[k].name, "with_value": int(counts[i + 1]), "of": int(counts[0])}
                    for i, k in enumerate(used)]
    elapsed_ms = (time.perf_counter() - started) * 1000
    return {"rows": rows, "total": total, "columns": cols, "custom_columns": extra_names, "fields_used": compiled.fields,
            "coverage": coverage,
            "sort": sort_key, "descending": descending, "elapsed_ms": round(elapsed_ms, 2),
            "compiled_where": compiled.where, "param_count": len(compiled.params)}


def validate_or_raise(query: str) -> None:
    compile_query(query, custom_ratios())


def validate(query: str) -> dict:
    try:
        compiled = compile_query(query, custom_ratios())
    except QueryError as exc:
        return {"ok": False, "error": exc.to_dict()}
    return {"ok": True, "fields_used": compiled.fields}
