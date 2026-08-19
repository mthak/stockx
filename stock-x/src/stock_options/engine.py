from __future__ import annotations

from .indicators import build_technicals
from .iv_history import hydrate_iv_history
from .models import AnalysisResult
from .providers.base import MarketDataProvider, OptionsDataProvider
from .providers.mock import MockDataProvider
from .recommendations import rank_puts
from .scoring import score_put_strategy


def analyze_symbol(symbol: str, provider: MarketDataProvider | OptionsDataProvider | None = None, *, market_regime_bullish: bool | None = None) -> AnalysisResult:
    data_provider = provider or MockDataProvider()
    market = data_provider.get_market_snapshot(symbol.upper())  # type: ignore[attr-defined]
    technicals = build_technicals(market)
    options = data_provider.get_options_snapshot(symbol.upper(), market.last_price)  # type: ignore[attr-defined]
    options = hydrate_iv_history(symbol.upper(), market.timestamp.date(), options)
    score = score_put_strategy(market, technicals, options, market_regime_bullish=market_regime_bullish)
    recommendations = rank_puts(market, technicals, options, score)
    return AnalysisResult(symbol.upper(), market, technicals, options, score, recommendations)
