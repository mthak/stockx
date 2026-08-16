# Long-Call Horizon Matrix

## Purpose

This engine ranks bullish long calls independently across four holding horizons. It is designed for directional convexity, not option income: the position needs positive momentum, relative strength, affordable implied volatility, and enough time for the thesis to develop.

## Contract definitions

| Horizon | Eligible DTE | Target DTE | Target delta | Managed time exit |
|---|---:|---:|---:|---:|
| Weekly | 7-14 | 10 | 0.625 | 2 DTE |
| Biweekly | 14-25 | 21 | 0.625 | 5 DTE |
| Monthly | 25-45 | 35 | 0.625 | 10 DTE |
| Long term | 60-90 | 75 | 0.625 | 21 DTE |

Managed positions use a 50% profit target and a 35% premium stop in addition to the horizon-specific time exit. Expiry tests ignore those exits and hold the modeled contract through expiration.

## Hard gates

A contract is rejected unless all applicable conditions pass:

- Bid/ask spread is below 2% of the midpoint.
- Open interest is above 1,000 contracts.
- Contract volume is at least 100.
- Delta is between 0.55 and 0.70.
- IV is no more than 1.10 times trailing realized volatility, or verified IV rank is 30 or lower.
- Verified IV percentile is 40 or lower.
- Price is above the 20-day EMA and the 20-day EMA is above the 50-day EMA.
- Twenty-day relative strength is positive.
- RSI is between 50 and 78.
- Daily and five-day momentum are positive.
- Earnings are not within the next two days.

Unavailable earnings and IV history do not silently pass as verified data. The candidate is marked with warnings so a user can check those inputs before trading.

## Score composition

| Component | Points | Intent |
|---|---:|---|
| Momentum velocity | 35 | Reward daily/five-day acceleration and aligned EMAs |
| Catalyst runway | 20 | Prefer an event shortly after expiration, allowing possible pre-event IV support without intentionally crossing the binary event |
| Relative strength and trend | 20 | Favor market leaders with constructive RSI |
| IV value | 15 | Favor options priced cheaply versus realized volatility and IV history |
| Contract efficiency | 10 | Reward target delta, target DTE, and a tight spread |

## External methodology check

The engine intentionally treats long calls differently from option-income trades. The [Options Industry Council long-call guide](https://www.optionseducation.org/strategies/all-strategies/long-call) describes the required bullish outlook, negative effect of time decay, and positive sensitivity to an IV increase. That supports the engine's momentum/trend, DTE, delta, and IV-value dimensions. It does not establish that any particular RSI, EMA, IV-rank, or spread threshold creates an edge; those remain StockX research parameters that must be validated out of sample.

An earnings event inside the contract is no longer scored as an automatic benefit. It receives a warning and a reduced catalyst score because the binary gap and post-event IV decline can offset a correct directional view. The highest catalyst score is reserved for a known event up to 14 days after expiration, when pre-event volatility may support the option without requiring the position to cross the event.

[SandiRidwan/option-scanner](https://github.com/SandiRidwan/option-scanner) validates several operational ideas—scheduled scans, persistent logging, alerts, and explicit liquidity inputs—but it is a custom 0DTE call-ranking bot. Its formula is not evidence for StockX's multi-horizon long-call thresholds, so no trading weights are copied from it.

## Commands

Run the proxy matrix locally from the repository root:

```bash
source .venv/bin/activate

stock-options backtest --version short_term --strategy long_call --horizon weekly --universe combined --start 2025-01-01 --end 2026-08-14 --top-movers 50 --limit 10 --rebalance-sessions 5 --exit-policy both
stock-options backtest --version short_term --strategy long_call --horizon biweekly --universe combined --start 2025-01-01 --end 2026-08-14 --top-movers 50 --limit 10 --rebalance-sessions 5 --exit-policy both
stock-options backtest --version short_term --strategy long_call --horizon monthly --universe combined --start 2025-01-01 --end 2026-08-14 --top-movers 50 --limit 10 --rebalance-sessions 5 --exit-policy both
stock-options backtest --version short_term --strategy long_call --horizon long_term --universe combined --start 2025-01-01 --end 2026-08-14 --top-movers 50 --limit 10 --rebalance-sessions 5 --exit-policy both
```

Reprice a generated report from the persistent Massive OPRA cache:

```bash
stock-options reprice-massive data/backtest/REPORT.json --source flatfiles --exit-policy both
```

## Research limitations

Proxy reports use Yahoo adjusted stock OHLCV and Black-Scholes option prices. They contain survivorship bias and cannot reproduce historical spreads, IV surfaces, event calendars, or executable fills. Massive repricing replaces modeled option paths with historical OPRA daily aggregates, but its conclusion is still limited by contract coverage, daily-bar resolution, and the number of independent signal cohorts.
