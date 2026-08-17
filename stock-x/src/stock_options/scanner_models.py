from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any


@dataclass(frozen=True)
class StockScanMetrics:
    symbol: str
    universes: tuple[str, ...]
    price: float
    daily_change: float
    return_5d: float
    return_20d: float
    relative_strength_20d: float
    rsi: float
    ema20: float
    ema50: float
    ema200: float
    support: float
    resistance: float
    atr_percent: float
    realized_volatility: float
    average_dollar_volume: float
    gap_percent: float
    bollinger_position: float | None = None


@dataclass(frozen=True)
class ScannerContract:
    expiration: date
    strike: float
    bid: float
    ask: float
    premium: float
    delta: float
    iv: float
    open_interest: int
    volume: int
    spread_ratio: float
    dte: int
    breakeven: float
    return_on_cash: float | None
    gamma: float | None = None
    theta: float | None = None
    vega: float | None = None
    greeks_source: str = "unavailable"


@dataclass(frozen=True)
class OptionSetupMetrics:
    """Point-in-time price/volume setup used by the v2 entry gates."""

    consolidation_sessions: int
    consolidation_range_atr: float
    breakout: bool
    breakout_percent: float
    relative_volume: float


@dataclass(frozen=True)
class PreparedScannerMarket:
    """One reusable market snapshot shared by all strategy scans in a refresh."""

    universe: str
    memberships: dict[str, tuple[str, ...]]
    frames: dict[str, Any]
    market_date: date
    metrics: tuple[StockScanMetrics, ...]


@dataclass(frozen=True)
class ScannerCandidate:
    rank: int
    strategy: str
    metrics: StockScanMetrics
    contract: ScannerContract
    score: float
    rating: str
    iv_rank: float | None
    iv_percentile: float | None
    iv_history_samples: int
    iv_to_realized: float
    earnings_in_days: int | None
    components: dict[str, float]
    rationale: tuple[str, ...]
    warnings: tuple[str, ...]
    strategy_version: str = "v1"
    gates_passed: bool = True
    gate_failures: tuple[str, ...] = ()
    data_quality: tuple[str, ...] = ()
    expected_move: float | None = None
    expected_lower_bound: float | None = None
    setup: OptionSetupMetrics | None = None
    ex_dividend_in_days: int | None = None
    dividend_amount: float | None = None
    annualized_premium_yield_percent: float | None = None
    return_if_called_percent: float | None = None
    mark_to_market_breakeven: float | None = None


@dataclass(frozen=True)
class ScannerResult:
    strategy: str
    universe: str
    source: str
    generated_at: datetime
    market_date: date
    universe_size: int
    discovery_count: int
    evaluated_count: int
    movers: tuple[StockScanMetrics, ...]
    candidates: tuple[ScannerCandidate, ...]
    warnings: tuple[str, ...]
    gate_rejections: dict[str, int] = field(default_factory=dict)
    watchlist: tuple[ScannerCandidate, ...] = ()
