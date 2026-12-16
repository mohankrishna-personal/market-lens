"""Command-line helpers.  Usage:  uv run python -m marketlens.cli <command> [options]

fetch     download exchange files into the raw cache only (no database access; safe to run
          while the app is open)
load      load cached files into the database (the app must be closed)
formulas  print the formula catalogue as Markdown
adjust    re-read stored corporate actions and rebuild the price-adjustment factors (the app must be closed)
pead      rebuild adjustment factors, then the PEAD event database (the app must be closed)
old-results  re-read annual results filed before XBRL with the current reader, from the cache (the app must be closed)
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, timedelta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="marketlens.cli", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--years", type=float, default=1.0)
    f.add_argument("--end", type=date.fromisoformat, default=None)
    f.add_argument("--no-bse", action="store_true")
    ld = sub.add_parser("load")
    ld.add_argument("--years", type=float, default=1.0)
    y = sub.add_parser("fetch-yahoo")
    y.add_argument("--universe", default="Nifty Total Market")
    y.add_argument("--limit", type=int, default=None)
    y.add_argument("--max-age-days", type=int, default=30)
    sub.add_parser("formulas")
    sub.add_parser("adjust", help="re-read stored corporate actions and rebuild the adjustment factors (no network)")
    sub.add_parser("pead", help="rebuild adjustment factors, then the PEAD event database (no network)")
    sub.add_parser("old-results", help="re-read annual results filed before XBRL with the current reader, from the cache (the app must be closed)")
    pu = sub.add_parser("pulse", help="Market Pulse: fetch today's NSE reports, optionally derivatives history, then rebuild breadth and mood")
    pu.add_argument("--history-years", type=float, default=0.0, help="also backfill participant and option open interest (2 = about half an hour; it pauses while the Mac sleeps)")
    pu.add_argument("--no-fetch", action="store_true", help="only rebuild breadth and mood from what is stored (no network)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.command == "fetch":
        from .ingest.fetch import fetch_range

        end = args.end or date.today()
        start = end - timedelta(days=int(args.years * 365.25))
        count = {"n": 0}

        def progress(res: dict) -> None:
            count["n"] += 1
            if res["trading"] or "error" in res:
                print(res["day"], ",".join(res["files"]) or "-", res.get("error", ""), flush=True)

        print(f"fetching {start} .. {end} (newest first)", flush=True)
        print(fetch_range(start, end, progress, include_bse=not args.no_bse), flush=True)
        return 0
    if args.command == "load":
        from .ingest import jobs

        end = date.today()
        start = end - timedelta(days=int(args.years * 365.25))
        print(jobs.load_range(start, end, network=False))
        return 0
    if args.command == "fetch-yahoo":
        import re
        import time

        from . import config
        from .providers import nse as nse_mod
        from .providers import yahoo

        safe = re.sub(r"[^a-z0-9]+", "_", args.universe.lower())
        listing = config.raw_cache_dir() / "nse" / f"indexlist_{safe}" / f"indexlist_{safe}.csv"
        if not listing.exists():
            print(f"index list for {args.universe!r} is not in the cache yet: run the security master job first")
            return 1
        symbols = nse_mod.parse_index_list(listing.read_bytes())["symbol"].dropna().tolist()[: args.limit]
        ok = failed = skipped = strikes = 0
        for i, symbol in enumerate(symbols, 1):
            try:
                path, fetched = yahoo.fetch_to_cache(symbol, args.max_age_days)
            except Exception as exc:  # rate limit or network: back off, stop after repeated failures
                failed += 1
                strikes += 1
                print(f"{i}/{len(symbols)} {symbol}: {type(exc).__name__}: {str(exc)[:120]}", flush=True)
                if strikes >= 5:
                    print("stopping: Yahoo keeps refusing; try again later", flush=True)
                    break
                time.sleep(30 * strikes)
                continue
            strikes = 0
            if not fetched:
                skipped += 1
                continue
            ok += int(path is not None)
            failed += int(path is None)
            print(f"{i}/{len(symbols)} {symbol}: {'ok' if path else 'no data'}", flush=True)
            time.sleep(1.0)
        print({"ok": ok, "failed": failed, "already_cached": skipped}, flush=True)
        return 0
    if args.command == "old-results":
        from .ingest import filings
        from .services import snapshot

        print(filings.reread_old_annuals(), flush=True)
        print({"snapshot_rows": snapshot.rebuild()}, flush=True)
        return 0
    if args.command in ("adjust", "pead"):
        from .db import sqlite
        from .ingest import daily

        print({"adjustment_rows": daily.rebuild_adjustment_factors()}, flush=True)
        sqlite.set_setting("snapshot_dirty", True)     # the screener snapshot uses adjusted prices: rebuilt at launch
        if args.command == "pead":
            from .services import pead

            print(pead.build_events(), flush=True)
        return 0
    if args.command == "pulse":
        from .ingest import market
        from .services import pulse

        if not args.no_fetch:
            print(market.run_daily(), flush=True)
            if args.history_years > 0:
                print(market.run_history(years=args.history_years), flush=True)
        print(pulse.build(), flush=True)
        return 0
    if args.command == "formulas":
        from .calc.catalogue import render_markdown

        sys.stdout.write(render_markdown())
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
