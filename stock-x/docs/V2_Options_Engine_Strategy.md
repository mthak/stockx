# StockX v2 Options Engine

## Purpose

V2 separates three decisions that v1 blended together:

1. **Discovery:** identify liquid stocks making unusually strong moves.
2. **Eligibility gates:** reject contracts or setups that do not match the strategy's risk regime.
3. **Ranking:** score only candidates that passed every verifiable hard gate.

The score is a ranking tool, not a substitute for the gates. Return on capital is a put tie-breaker rather than a reason to accept a dangerous strike.

## Short put engine

The short-put strategy sells volatility in a neutral-to-bullish setup. A live candidate must pass:

- 25–45 DTE.
- Delta from -0.20 through -0.10.
- IV / trailing 20-session realized volatility of at least 1.15, or IV rank of at least 50.
- IV percentile of at least 60 when 20 or more point-in-time IV samples exist.
- Strike no more than one-quarter ATR above the one-standard-deviation lower expected boundary.
- Bid/ask spread below 5% and open interest above 1,000.
- No known earnings event before expiration.

Expected move is calculated as:

`spot × annualized implied volatility × sqrt(DTE / 365)`

Candidates passing those gates receive up to 100 points:

| Component | Points |
| --- | ---: |
| Variance risk premium (IV versus realized volatility) | 30 |
| Expected-move strike safety | 30 |
| Trend and relative-strength regime | 20 |
| Contract liquidity | 10 |
| Event and gap risk | 10 |

ROC is used only to break otherwise similar ranks.

The v2 managed-exit experiment uses a 50% premium-capture target, a 7-DTE exit, and a close below the strike/structural-support threshold. It deliberately removes the option-premium stop that caused 113 stops in the first actual OPRA put test.

## Long call engine

The long-call strategy buys convex bullish exposure only after confirmation. A live candidate must pass:

- 60–120 DTE.
- Delta from 0.55 through 0.70.
- IV / trailing realized volatility no greater than 1.10.
- IV percentile no greater than 40 when 20 or more point-in-time samples exist.
- Bid/ask spread below 2%, open interest above 1,000, and contract volume of at least 100.
- A 2–5 session consolidation no wider than 3 ATR, followed by a breakout with relative volume of at least 1.20.
- No earnings event in the next seven calendar days. A later catalyst inside the option's life can improve the score, but does not override the entry gates.

Candidates passing those gates receive up to 100 points:

| Component | Points |
| --- | ---: |
| Breakout velocity, compression, and volume | 30 |
| Relative strength and trend | 20 |
| IV value | 20 |
| Delta/DTE contract efficiency | 15 |
| Catalyst runway | 10 |
| Contract liquidity | 5 |

The v2 managed-exit experiment uses +50%, -35%, and a 21-DTE time exit.

## Missing-data policy

Unknown data is never invented:

- Fewer than 20 point-in-time IV observations produces `iv_percentile_unverified`.
- An unavailable earnings date produces `event_calendar_unverified` and a manual-verification warning.
- Massive OPRA daily aggregate files contain OHLCV but not historical bid/ask quotes or open interest. Aggregate-based research therefore records `contract_liquidity_proxy_only`; it is not labeled live-eligible.

This distinction is important: a historical result can test direction, strike, IV/HV, and exit behavior while still being unable to prove an executable fill.

## External scanner review

We reviewed [SandiRidwan/option-scanner](https://github.com/SandiRidwan/option-scanner). Its operational layout—scanner, scorer, persistence/output, scheduling, and alerts—is sensible for a small automation service. Its trading score is not suitable for StockX:

- The function called “delta score” measures strike/spot moneyness; it does not calculate delta.
- The function called “gamma score” scores IV inside a preferred range; it does not calculate gamma.
- The scanner can admit a bid/ask spread as wide as 50%.
- Same-day volume/OI is cross-sectionally min-max normalized, so the score changes with the day's outliers and is not calibrated across dates.
- It focuses on calls expiring in 0–7 days, has no point-in-time historical option backtest, and uses AI to explain a signal rather than validate it.

We retain the modular pipeline idea. We do not copy its “Kill Shot” weights, Greek labels, liquidity thresholds, or 0DTE premise. Volume/OI may later be tested as a secondary unusual-activity feature, never as proof of predictive edge.

## Commands

Run these in a terminal from the project directory:

```bash
source .venv/bin/activate
stock-options scan --version v2 --strategy both --universe combined --top-movers 50 --limit 25
```

Run the transparent synthetic-options v2 experiment:

```bash
stock-options backtest --version v2 --strategy both --universe combined --start 2024-01-01 --end 2026-08-14 --top-movers 50 --limit 10 --rebalance-sessions 5 --exit-policy both
```

The synthetic experiment is for fast parameter rejection. Final conclusions require Massive historical option prices. Daily aggregate repricing still carries the liquidity limitations described above.

## Next validation matrix

- Put IV/HV minimum: 1.00, 1.10, 1.15, 1.20.
- Put delta bands: 0.10–0.15, 0.15–0.20, and 0.10–0.20 absolute delta.
- Put exits: expiry; 50% + 7 DTE; structural break variants.
- Call consolidation: 2, 3, and 5 sessions.
- Call IV/HV maximum: 0.90, 1.00, and 1.10.
- Call exits: +50%/-35%/21 DTE and expiry.
- Use chronological train, validation, and untouched out-of-sample periods. Do not select the production rules from full-period results.
