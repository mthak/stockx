from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

from .config import SUPPORTED_SYMBOLS
from .engine import analyze_symbol
from .providers import MassiveDataProvider, YahooFinanceDataProvider
from .scanner_store import ScannerSnapshotStore
from .scanner_refresh import DEFAULT_SCAN_MATRIX, scanner_variant

load_dotenv()

PROJECT_DIR = Path(__file__).resolve().parents[2]
SCANNER_REFRESH_SECONDS = int(os.getenv("SCANNER_REFRESH_SECONDS", "600"))
SCANNER_AUTO_REFRESH = os.getenv("SCANNER_AUTO_REFRESH", "true").lower() in {"1", "true", "yes"}
SCANNER_REFRESH_MATRIX = DEFAULT_SCAN_MATRIX
_scanner_refresh_task: asyncio.Task[None] | None = None
_scanner_scheduler_task: asyncio.Task[None] | None = None
_scanner_refresh_started_at: datetime | None = None
_scanner_refresh_completed_at: datetime | None = None
_scanner_refresh_error: str | None = None

app = FastAPI(title="StockX Market API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000", "http://127.0.0.1:3000", "http://localhost:3001", "http://127.0.0.1:3001"], allow_methods=["GET"], allow_headers=["*"])


def _scanner_variant(version: str, horizon: str) -> str:
    return scanner_variant(version, horizon)


def _scanner_snapshot_times() -> list[datetime]:
    store = ScannerSnapshotStore()
    snapshots = tuple(
        store.load(strategy, "combined", _scanner_variant(version, horizon))
        for strategy, version, horizon in SCANNER_REFRESH_MATRIX
    )
    values: list[datetime] = []
    for payload in snapshots:
        raw = payload.get("generated_at") if payload else None
        if raw:
            parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            values.append(parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc))
    return values


def _scanner_refresh_metadata() -> dict[str, Any]:
    times = _scanner_snapshot_times()
    last_updated = min(times) if len(times) == len(SCANNER_REFRESH_MATRIX) else None
    now = datetime.now(timezone.utc)
    freshness_anchor = last_updated or _scanner_refresh_completed_at
    stale = freshness_anchor is None or now - freshness_anchor >= timedelta(seconds=SCANNER_REFRESH_SECONDS)
    refreshing = _scanner_refresh_task is not None and not _scanner_refresh_task.done()
    return {
        "refreshing": refreshing,
        "stale": stale,
        "last_updated": last_updated.isoformat() if last_updated else None,
        "refresh_started_at": _scanner_refresh_started_at.isoformat() if _scanner_refresh_started_at else None,
        "refresh_completed_at": _scanner_refresh_completed_at.isoformat() if _scanner_refresh_completed_at else None,
        "next_refresh_at": (freshness_anchor + timedelta(seconds=SCANNER_REFRESH_SECONDS)).isoformat() if freshness_anchor else None,
        "interval_seconds": SCANNER_REFRESH_SECONDS,
        "error": _scanner_refresh_error,
    }


def _run_scanner_refresh() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "stock_options.cli", "scan-matrix", "--provider", "auto", "--universe", "combined", "--top-movers", "50", "--limit", "25", "--covered-call-yield-cap", "25"],
        cwd=PROJECT_DIR, capture_output=True, text=True, timeout=1800,
    )
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()[-500:]
        raise RuntimeError(f"scanner matrix refresh failed: {detail}")
    if result.stdout.strip():
        report = json.loads(result.stdout)
        if report.get("failed"):
            failed = [
                f"{item['strategy']}/{item['horizon']}"
                for item in report.get("results", [])
                if item.get("status") == "failed"
            ]
            raise RuntimeError(f"scanner matrix partially refreshed; failed: {', '.join(failed)}")


async def _refresh_scanners() -> None:
    global _scanner_refresh_error, _scanner_refresh_completed_at
    try:
        await asyncio.to_thread(_run_scanner_refresh)
        _scanner_refresh_error = None
    except Exception as error:
        _scanner_refresh_error = str(error)[:500]
    finally:
        _scanner_refresh_completed_at = datetime.now(timezone.utc)


def _start_scanner_refresh() -> None:
    global _scanner_refresh_task, _scanner_refresh_started_at
    if _scanner_refresh_task is not None and not _scanner_refresh_task.done():
        return
    _scanner_refresh_started_at = datetime.now(timezone.utc)
    _scanner_refresh_task = asyncio.create_task(_refresh_scanners())


async def _scanner_scheduler() -> None:
    while True:
        if _scanner_refresh_metadata()["stale"]:
            _start_scanner_refresh()
        await asyncio.sleep(30)


@app.on_event("startup")
async def start_scanner_scheduler() -> None:
    global _scanner_scheduler_task
    if SCANNER_AUTO_REFRESH:
        _scanner_scheduler_task = asyncio.create_task(_scanner_scheduler())


@app.on_event("shutdown")
async def stop_scanner_scheduler() -> None:
    if _scanner_scheduler_task:
        _scanner_scheduler_task.cancel()


def _provider_candidates() -> list[tuple[str, MassiveDataProvider | YahooFinanceDataProvider]]:
    requested = os.getenv("MARKET_DATA_PROVIDER", "massive" if os.getenv("MASSIVE_API_KEY") else "yahoo").lower()
    if requested == "massive":
        candidates: list[tuple[str, MassiveDataProvider | YahooFinanceDataProvider]] = [("massive", MassiveDataProvider())]
        if os.getenv("MASSIVE_STRICT", "false").lower() not in {"1", "true", "yes"}:
            candidates.append(("yfinance", YahooFinanceDataProvider()))
        return candidates
    if requested == "yahoo":
        return [("yfinance", YahooFinanceDataProvider())]
    raise ValueError(f"Unsupported MARKET_DATA_PROVIDER: {requested}")


def _market_payload(symbol: str) -> tuple[str, dict[str, Any]]:
    errors: list[str] = []
    for provider_name, provider in _provider_candidates():
        try:
            market = provider.get_market_snapshot(symbol)
            previous_close = market.history[-2].close
            change = ((market.last_price - previous_close) / previous_close) * 100
            return provider_name, {
                "symbol": symbol,
                "name": symbol,
                "price": market.last_price,
                "change": round(change, 4),
                "timestamp": market.timestamp.isoformat(),
                "history": [{"date": bar.timestamp.date().isoformat(), "open": bar.open, "high": bar.high, "low": bar.low, "close": bar.close, "volume": bar.volume} for bar in market.history],
            }
        except Exception as error:
            errors.append(f"{provider_name}: {error}")
    raise RuntimeError("; ".join(errors))


@app.get("/health")
def health() -> dict[str, str]:
    providers = [name for name, _ in _provider_candidates()]
    return {"status": "ok", "provider": providers[0], "fallback": ",".join(providers[1:]) or "none"}


@app.get("/api/market")
async def market(symbols: str = Query(default=",".join(SUPPORTED_SYMBOLS))) -> dict[str, Any]:
    requested = list(dict.fromkeys(symbol.strip().upper() for symbol in symbols.split(",") if symbol.strip()))
    unsupported = [symbol for symbol in requested if symbol not in SUPPORTED_SYMBOLS]
    if unsupported:
        raise HTTPException(status_code=400, detail=f"Unsupported symbols: {', '.join(unsupported)}")
    try:
        results = await asyncio.gather(*(asyncio.to_thread(_market_payload, symbol) for symbol in requested))
        sources = {source for source, _ in results}
        return {"source": next(iter(sources)) if len(sources) == 1 else "mixed", "mode": "automatic-fallback", "data": [payload for _, payload in results]}
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"All market providers failed: {error}") from error


@app.get("/api/analyze/{symbol}")
async def analyze(symbol: str) -> dict[str, Any]:
    symbol = symbol.upper()
    if symbol not in SUPPORTED_SYMBOLS:
        raise HTTPException(status_code=400, detail=f"Unsupported symbol: {symbol}")
    try:
        errors: list[str] = []
        for provider_name, provider in _provider_candidates():
            try:
                result = await asyncio.to_thread(analyze_symbol, symbol, provider)
                payload = _json_safe(asdict(result))
                payload["source"] = provider_name
                if errors:
                    payload["provider_fallback"] = errors
                return payload
            except Exception as error:
                errors.append(f"{provider_name}: {error}")
        raise RuntimeError("; ".join(errors))
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"All analysis providers failed: {error}") from error


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


@app.get("/api/scanner/{strategy}")
async def scanner(strategy: str, universe: str = Query(default="combined"), limit: int = Query(default=20, ge=1, le=25), horizon: str = Query(default="standard")) -> dict[str, Any]:
    if strategy not in {"put_sell", "long_call", "covered_call"}:
        raise HTTPException(status_code=400, detail=f"Unsupported scanner strategy: {strategy}")
    if universe not in {"combined", "sp500", "nasdaq100"}:
        raise HTTPException(status_code=400, detail=f"Unsupported scanner universe: {universe}")
    if horizon not in {"standard", "weekly", "biweekly", "monthly", "long_term"}:
        raise HTTPException(status_code=400, detail=f"Unsupported scanner horizon: {horizon}")
    if strategy == "put_sell" and horizon in {"monthly", "long_term"}:
        raise HTTPException(status_code=400, detail="put_sell supports only standard, weekly, or biweekly horizons")
    if strategy == "covered_call" and horizon == "long_term":
        raise HTTPException(status_code=400, detail="covered_call supports only weekly, biweekly, or monthly horizons")
    if strategy == "covered_call" and horizon == "standard":
        raise HTTPException(status_code=400, detail="Covered calls require weekly, biweekly, or monthly horizon")
    version = "v3" if strategy == "covered_call" and horizon == "monthly" else "short_term" if horizon != "standard" else "v2"
    variant = _scanner_variant(version, horizon)
    payload = await asyncio.to_thread(ScannerSnapshotStore().load, strategy, universe, variant)
    if payload is None:
        raise HTTPException(status_code=404, detail=f"No {strategy}/{universe}/{horizon} scan exists. Run the matching stock-options scan command.")
    if universe == "combined" and _scanner_refresh_metadata()["stale"]:
        _start_scanner_refresh()
    payload["candidates"] = payload.get("candidates", [])[:limit]
    payload["watchlist"] = payload.get("watchlist", [])[:limit]
    payload["requested_limit"] = limit
    payload["refresh"] = _scanner_refresh_metadata()
    return payload


@app.get("/api/scanner-status")
async def scanner_status() -> dict[str, Any]:
    metadata = _scanner_refresh_metadata()
    if metadata["stale"]:
        _start_scanner_refresh()
        metadata = _scanner_refresh_metadata()
    return metadata


def run() -> None:
    import uvicorn

    uvicorn.run("stock_options.api:app", host=os.getenv("STOCKX_API_HOST", "127.0.0.1"), port=int(os.getenv("STOCKX_API_PORT", "8000")), reload=False)
