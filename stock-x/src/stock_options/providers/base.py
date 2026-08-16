from typing import Protocol

from ..models import MarketSnapshot, OptionsSnapshot


class MarketDataProvider(Protocol):
    def get_market_snapshot(self, symbol: str) -> MarketSnapshot: ...


class OptionsDataProvider(Protocol):
    def get_options_snapshot(self, symbol: str, spot: float) -> OptionsSnapshot: ...

