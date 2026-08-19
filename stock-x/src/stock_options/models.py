from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any


@dataclass(frozen=True)
class PriceBar:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int


@dataclass(frozen=True)
class MarketSnapshot:
    symbol: str
    timestamp: datetime
    last_price: float
    history: tuple[PriceBar, ...]
    vwap: float
    earnings_in_days: int | None = None


@dataclass(frozen=True)
class TechnicalSnapshot:
    ema20: float
    ema50: float
    ema200: float
    rsi: float
    macd: float
    macd_signal: float
    bollinger_upper: float
    bollinger_middle: float
    bollinger_lower: float
    atr: float
    relative_volume: float
    support: float
    resistance: float


@dataclass(frozen=True)
class OptionsContract:
    expiration: date
    strike: float
    bid: float
    ask: float
    volume: int
    open_interest: int
    iv: float
    delta: float
    gamma: float
    theta: float
    vega: float

    @property
    def midpoint(self) -> float:
        return round((self.bid + self.ask) / 2, 2)

    @property
    def spread_ratio(self) -> float:
        return (self.ask - self.bid) / self.midpoint if self.midpoint else 1.0


@dataclass(frozen=True)
class OptionsSnapshot:
    iv_rank: float | None
    iv_percentile: float | None
    put_call_ratio: float
    expected_move: float
    contracts: tuple[OptionsContract, ...]
    atm_iv: float | None = None
    iv_history_samples: int = 0
    iv_history_low: float | None = None
    iv_history_high: float | None = None


@dataclass(frozen=True)
class SignalResult:
    name: str
    value: float
    score: float
    max_score: float
    direction: str
    confidence: float
    explanation: str


@dataclass(frozen=True)
class RiskWarning:
    code: str
    severity: str
    message: str


@dataclass(frozen=True)
class StrategyScore:
    strategy: str
    total_score: float
    rating: str
    components: tuple[SignalResult, ...]
    warnings: tuple[RiskWarning, ...]


@dataclass(frozen=True)
class Recommendation:
    expiration: date
    strike: float
    premium: float
    breakeven: float
    delta: float
    estimated_probability_of_profit: float
    open_interest: int
    bid: float
    ask: float
    score: float
    rationale: tuple[str, ...]
    annualized_return: float = 0.0
    theta: float = 0.0


@dataclass(frozen=True)
class AnalysisResult:
    symbol: str
    market: MarketSnapshot
    technicals: TechnicalSnapshot
    options: OptionsSnapshot
    strategy_score: StrategyScore
    recommendations: tuple[Recommendation, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
