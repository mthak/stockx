from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from dataclasses import asdict
from datetime import date, datetime

from .engine import analyze_symbol
from .disk_cache import JsonDiskCache
from .backtest import HistoricalOptionsBacktester
from .iv_history import IVHistoryStore
from .massive_iv_backfill import MassiveIVBackfiller
from .historical_options import MassiveHistoricalOptionsSource
from .massive_reprice import MassiveHistoricalRepricer
from .flatfile_reprice import MassiveFlatFileRepricer, MassiveFlatFileStore, MassiveStockFlatFileStore
from .providers import MassiveDataProvider, TradierDataProvider, YahooFinanceDataProvider
from .scanner_store import ScannerSnapshotStore
from .scanner_yahoo import YahooDailyScanner
from .scanner_massive import MassiveDailyScanner
from .scanner_refresh import refresh_scanner_matrix
from dotenv import load_dotenv


def _json_default(value: object) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Deterministic stock options decision-support engine")
    subparsers = parser.add_subparsers(dest="command", required=True)
    analyze = subparsers.add_parser("analyze", help="Analyze a supported symbol")
    analyze.add_argument("symbol")
    analyze.add_argument("--strategy", default="put_sell", choices=("put_sell",))
    analyze.add_argument("--provider", default="mock", choices=("mock", "massive", "yahoo", "tradier"))
    backfill = subparsers.add_parser("backfill-iv", help="Backfill weekly near-ATM 30-DTE IV history from Massive")
    backfill.add_argument("symbols", nargs="+")
    backfill.add_argument("--weeks", type=int, default=52)
    backfill.add_argument("--request-interval", type=float, default=13, help="Seconds between Massive calls (13 suits five requests/minute plans)")
    scan = subparsers.add_parser("scan", help="Build a cached daily put or bullish-call rotation scan")
    scan.add_argument("--strategy", default="both", choices=("put_sell", "long_call", "covered_call", "both", "wheel"))
    scan.add_argument("--universe", default="combined", choices=("combined", "sp500", "nasdaq100"))
    scan.add_argument("--top-movers", type=int, default=50)
    scan.add_argument("--limit", type=int, default=25)
    scan.add_argument("--version", default="v1", choices=("v1", "v2", "v3", "short_term"), help="Strategy gate/scoring version; v3 is covered-call only")
    scan.add_argument("--horizon", default="standard", choices=("standard", "weekly", "biweekly", "monthly", "long_term"), help="Expiration horizon for short_term scans")
    scan.add_argument("--provider", default="auto", choices=("auto", "massive", "yahoo"), help="Scanner feed; auto prefers Massive and falls back to Yahoo")
    scan.add_argument("--covered-call-yield-cap", type=float, default=float(os.getenv("COVERED_CALL_V3_YIELD_CAP_PERCENT", "25")), help="Annualized yield percentage receiving all 10 V3 income points")
    scan_matrix = subparsers.add_parser("scan-matrix", help="Refresh every dashboard scan with shared strategy-specific discovery data")
    scan_matrix.add_argument("--universe", default="combined", choices=("combined", "sp500", "nasdaq100"))
    scan_matrix.add_argument("--top-movers", type=int, default=50)
    scan_matrix.add_argument("--limit", type=int, default=25)
    scan_matrix.add_argument("--provider", default="auto", choices=("auto", "massive", "yahoo"))
    scan_matrix.add_argument("--covered-call-yield-cap", type=float, default=float(os.getenv("COVERED_CALL_V3_YIELD_CAP_PERCENT", "25")))
    backtest = subparsers.add_parser("backtest", help="Backtest top-ranked puts and calls with transparent proxy option prices")
    backtest.add_argument("--strategy", default="both", choices=("put_sell", "long_call", "covered_call", "both", "wheel"))
    backtest.add_argument("--universe", default="combined", choices=("combined", "sp500", "nasdaq100"))
    backtest.add_argument("--start", type=date.fromisoformat, required=True)
    backtest.add_argument("--end", type=date.fromisoformat, required=True)
    backtest.add_argument("--top-movers", type=int, default=50)
    backtest.add_argument("--limit", type=int, default=10)
    backtest.add_argument("--rebalance-sessions", type=int, default=5)
    backtest.add_argument("--put-iv-multiplier", type=float, default=1.15)
    backtest.add_argument("--call-iv-multiplier", type=float, default=1.05)
    backtest.add_argument("--exit-policy", default="both", choices=("expiry", "managed", "both"))
    backtest.add_argument("--version", default="v1", choices=("v1", "v2", "v3", "short_term"), help="Strategy gate/scoring version; v3 is covered-call only")
    backtest.add_argument("--horizon", default="standard", choices=("standard", "weekly", "biweekly", "monthly", "long_term"), help="Expiration horizon for short_term tests")
    backtest.add_argument("--covered-call-yield-cap", type=float, default=float(os.getenv("COVERED_CALL_V3_YIELD_CAP_PERCENT", "25")), help="Annualized yield percentage receiving all 10 V3 income points")
    reprice = subparsers.add_parser("reprice-massive", help="Replace proxy option prices in a backtest report with Massive historical OHLC")
    reprice.add_argument("report")
    reprice.add_argument("--exit-policy", default="both", choices=("expiry", "managed", "both"))
    reprice.add_argument("--max-trades", type=int)
    reprice.add_argument("--target-matches", type=int, help="Stop after this many contracts match the historical gates")
    reprice.add_argument("--request-interval", type=float, default=0.25)
    reprice.add_argument("--output-dir", default="data/backtest/actual")
    reprice.add_argument("--source", default="flatfiles", choices=("flatfiles", "rest"))
    reprice.add_argument("--trade-start", type=date.fromisoformat, help="Only reprice trades entered on or after this date")
    reprice.add_argument("--trade-end", type=date.fromisoformat, help="Only reprice trades entered on or before this date")
    cache_status = subparsers.add_parser("cache-status", help="Show the persistent local Massive OPRA cache")
    args = parser.parse_args()
    if args.command == "cache-status":
        print(json.dumps({
            "option_flatfiles": MassiveFlatFileStore().cache_status(),
            "stock_flatfiles": MassiveStockFlatFileStore().cache_status(),
            "scanner": JsonDiskCache().status(),
        }, indent=2))
        return
    if args.command == "backfill-iv":
        provider = MassiveDataProvider(minimum_interval_seconds=args.request_interval, rate_limit_retries=4)
        store = IVHistoryStore()
        for symbol in args.symbols:
            result = MassiveIVBackfiller(provider, store).backfill(symbol, weeks=args.weeks)
            print(json.dumps(asdict(result), default=_json_default, indent=2))
        return
    if args.command == "scan-matrix":
        report = refresh_scanner_matrix(
            provider=args.provider,
            universe=args.universe,
            top_movers=args.top_movers,
            candidate_limit=args.limit,
            covered_call_yield_cap=args.covered_call_yield_cap / 100,
        )
        print(json.dumps(report, default=_json_default, indent=2))
        if report["saved"] == 0:
            raise RuntimeError("Every scanner matrix entry failed; existing snapshots were preserved")
        return
    if args.command == "scan":
        store = ScannerSnapshotStore()
        strategies = ("put_sell", "covered_call") if args.strategy == "wheel" else ("put_sell", "long_call") if args.strategy == "both" else (args.strategy,)
        for strategy in strategies:
            requested_provider = os.getenv("SCANNER_DATA_PROVIDER", args.provider).lower()
            provider_names = ("yahoo",) if requested_provider == "yahoo" else ("massive", "yahoo")
            errors: list[str] = []
            result = None
            for provider_name in provider_names:
                try:
                    scanner = MassiveDailyScanner() if provider_name == "massive" else YahooDailyScanner()
                    attempt = scanner.scan(
                        strategy, universe=args.universe, top_movers=args.top_movers,
                        candidate_limit=args.limit, version=args.version, horizon=args.horizon,
                        covered_call_yield_cap=args.covered_call_yield_cap / 100,
                    )
                    if attempt.discovery_count == 0 or attempt.evaluated_count == 0:
                        raise RuntimeError("no usable discovery or option-chain data")
                    result = attempt
                    break
                except Exception as error:
                    errors.append(f"{provider_name}: {error}")
            if result is None:
                raise RuntimeError(
                    "All scanner providers failed; existing snapshot was preserved. " + "; ".join(errors)
                )
            variant = f"v3_{args.horizon}" if args.version == "v3" else args.horizon if args.version == "short_term" else "v2" if args.version == "v2" else None
            output = store.save_result(result, strategy, args.universe, variant)
            print(json.dumps({"strategy": strategy, "version": args.version, "horizon": args.horizon, "provider": result.source, "provider_failures": errors, "universe": args.universe, "market_date": result.market_date, "universe_size": result.universe_size, "movers": result.discovery_count, "evaluated": result.evaluated_count, "candidates": len(result.candidates), "watchlist": len(result.watchlist), "gate_rejections": result.gate_rejections, "output": str(output)}, default=_json_default, indent=2))
        return
    if args.command == "reprice-massive":
        payload = json.loads(Path(args.report).read_text(encoding="utf-8"))
        if args.trade_start or args.trade_end:
            payload["trades"] = [
                trade for trade in payload.get("trades") or []
                if (args.trade_start is None or date.fromisoformat(trade["entry_date"]) >= args.trade_start)
                and (args.trade_end is None or date.fromisoformat(trade["entry_date"]) <= args.trade_end)
            ]
        historical_source = MassiveHistoricalOptionsSource(MassiveDataProvider(minimum_interval_seconds=args.request_interval, rate_limit_retries=4))
        repricer = MassiveFlatFileRepricer(MassiveFlatFileStore(), historical_source, MassiveStockFlatFileStore()) if args.source == "flatfiles" else MassiveHistoricalRepricer(historical_source)
        policies = ("expiry", "managed") if args.exit_policy == "both" else (args.exit_policy,)
        for policy in policies:
            result = repricer.reprice(payload, exit_policy=policy, max_trades=args.max_trades, target_matches=args.target_matches) if args.source == "flatfiles" else repricer.reprice(payload, exit_policy=policy, max_trades=args.max_trades)
            stem = Path(args.report).stem
            date_suffix = f"_{args.trade_start or 'begin'}_{args.trade_end or 'end'}" if args.trade_start or args.trade_end else ""
            output = Path(args.output_dir) / f"{stem}{date_suffix}_massive_{policy}.json"
            MassiveHistoricalRepricer.save(result, output)
            print(json.dumps({
                "strategy": result.strategy, "exit_policy": policy,
                "requested_trades": result.requested_trades, "repriced_trades": result.repriced_trades,
                "coverage_percent": result.coverage_percent, "win_rate_percent": result.win_rate_percent,
                "average_return_percent": result.average_return_percent,
                "modeled_portfolio_return_percent": result.modeled_portfolio_return_percent,
                "maximum_drawdown_percent": result.maximum_drawdown_percent, "output": str(output),
            }, indent=2))
        return
    if args.command == "backtest":
        backtester = HistoricalOptionsBacktester()
        strategies = ("put_sell", "covered_call") if args.strategy == "wheel" else ("put_sell", "long_call") if args.strategy == "both" else (args.strategy,)
        policies = ("expiry", "managed") if args.exit_policy == "both" else (args.exit_policy,)
        for strategy in strategies:
            for policy in policies:
                result = backtester.run(
                    strategy,
                    start=args.start,
                    end=args.end,
                    universe=args.universe,
                    top_movers=args.top_movers,
                    top_candidates=args.limit,
                    rebalance_sessions=args.rebalance_sessions,
                    volatility_multiplier=args.put_iv_multiplier if strategy in {"put_sell", "covered_call"} else args.call_iv_multiplier,
                    exit_policy=policy,
                    version=args.version,
                    horizon=args.horizon,
                    covered_call_yield_cap=args.covered_call_yield_cap / 100,
                )
                json_path, csv_path = backtester.save(result)
                print(json.dumps({
                    "strategy": strategy,
                    "version": args.version,
                    "horizon": args.horizon,
                    "period": [result.start_date, result.end_date],
                    "signals": result.signal_count,
                    "trades": result.trade_count,
                    "volatility_multiplier": result.volatility_multiplier,
                    "covered_call_yield_cap_percent": result.covered_call_yield_cap_percent,
                    "exit_policy": result.exit_policy,
                    "win_rate_percent": result.win_rate_percent,
                    "average_trade_return_percent": result.average_trade_return_percent,
                    "modeled_portfolio_return_percent": result.modeled_portfolio_return_percent,
                    "annualized_return_percent": result.annualized_return_percent,
                    "maximum_drawdown_percent": result.maximum_drawdown_percent,
                    "benchmark_return_percent": result.benchmark_return_percent,
                    "json": str(json_path),
                    "csv": str(csv_path),
                }, default=_json_default, indent=2))
        return
    provider = MassiveDataProvider() if args.provider == "massive" else TradierDataProvider() if args.provider == "tradier" else YahooFinanceDataProvider() if args.provider == "yahoo" else None
    try:
        result = analyze_symbol(args.symbol, provider=provider)
    except RuntimeError as error:
        if args.provider != "massive" or ("HTTP 401" not in str(error) and "HTTP 403" not in str(error) and "HTTP 429" not in str(error)):
            raise
        print(f"Massive unavailable for this analysis ({error}); falling back to Yahoo Finance.", file=sys.stderr)
        result = analyze_symbol(args.symbol, provider=YahooFinanceDataProvider())
    print(json.dumps(asdict(result), default=_json_default, indent=2))


if __name__ == "__main__":
    main()
