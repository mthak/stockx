# StockX Weekly, Biweekly, and Monthly Wheel Research Engine

## Scope

This is an additional short-duration income engine. It does not replace the 25–45 DTE v2 cash-secured put engine or the 60–120 DTE v2 long-call engine.

The initial implementation evaluates two independently testable wheel legs:

- Cash-secured puts, where each contract reserves `strike × 100` in cash.
- Covered calls, where each contract requires ownership of 100 shares.

A covered-call scan is not permission to sell a naked call. StockX marks share ownership as a required data-quality condition. A future stateful wheel simulator will carry assignment, cost basis, share inventory, and rolls across cycles; the current backtest treats each put or buy/write call as an independent cohort.

## Repository review

### AllYouNeedIsWheel

[AllYouNeedIsWheel](https://github.com/xiao81/AllYouNeedIsWheel) is useful as an application architecture reference. It connects to Interactive Brokers, retrieves positions and chains, supports cash-secured puts and covered calls, tracks orders in SQLite, provides rollover workflows, and exposes a web UI.

It does not publish a validated weekly selection formula or historical performance study. We borrow the separation of portfolio state, chain analysis, order workflow, frozen/live data labels, and rolling operations. We do not infer an edge from the repository.

### option-scanner

[SandiRidwan/option-scanner](https://github.com/SandiRidwan/option-scanner) is useful for scheduling, persistent signal logging, alerts, and operational monitoring. It is a 0DTE long-call alert bot, not a wheel system. Its named delta and gamma scores do not calculate those Greeks, and its cross-sectional score has no point-in-time options backtest. StockX does not use its Kill Shot formula or 0DTE premise.

## Expiration profiles

| Profile | Eligible DTE | Target |
|---|---:|---:|
| Weekly cash-secured put | 5–9 | 7 DTE |
| Biweekly cash-secured put | 10–18 | 14 DTE |
| Weekly covered call | 5–7 | 7 DTE |
| Biweekly covered call | 10–14 | 14 DTE |
| Monthly covered call | 30–45 | 35 DTE |

We intentionally exclude 0–2 DTE contracts. Gamma, assignment, gap, and execution risks become disproportionate near expiration.

## Common hard gates

- Bid/ask spread below 5% of midpoint.
- Open interest above 1,000.
- Contract volume of at least 50.
- IV / trailing 20-session realized volatility at least 1.10, or verified IV rank at least 30. IV rank above 50 receives stronger preference.
- No known earnings event inside the trade window plus one day.
- Average underlying dollar volume of at least $25 million through the existing discovery engine.

Unavailable earnings or IV history is visibly marked for manual verification. It is never silently treated as verified.

## Cash-secured put leg

- Delta from -0.25 through -0.15.
- Strike at or below the one-standard-deviation lower expected boundary, with a half-ATR listed-strike tolerance.
- Positive trend and relative strength improve ranking but do not replace strike/volatility gates.
- Return on cash is only 5% of the score, preventing premium chasing.

## Covered-call leg

- Delta from 0.15 through 0.30.
- Strike at or above the one-standard-deviation upper expected boundary, with a half-ATR listed-strike tolerance.
- Strike must also be at least 1.5 ATR above spot; two ATR is preferred when sufficient premium and liquidity remain.
- Underlying must be above its 50-day EMA.
- RSI below 40 is blocked. RSI above 60 is preferred as a local-strength timing condition, but RSI alone is not an entry signal.
- Price near the 20-session, two-standard-deviation upper Bollinger Band improves the timing score. This is advisory because trends can persist near the band.
- An extremely extended daily move is penalized because short calls cap upside immediately after a breakout.
- Ownership of 100 shares per contract is mandatory.
- Declared ex-dividend dates and early-assignment risk are checked using Massive dividend data. Unavailable or undeclared future events still require manual verification.

## Contract and risk indicators shown in the dashboard

| Indicator | Covered-call interpretation |
|---|---|
| Delta | Target 0.15–0.30. Higher delta generally means more credit and a greater chance of finishing in the money; lower delta preserves more upside room. Delta is not a literal assignment probability. |
| Gamma | Shows how quickly delta may change for a $1 underlying move. Short-dated calls can acquire directional exposure quickly as spot approaches the strike. |
| Theta/day | Estimate of one day's option-value change from time passage, all else equal. A short call generally benefits from negative option theta, but realized P/L is not theta alone. |
| DTE | Weekly 5–7, biweekly 10–14, and monthly covered calls 30–45 days. |
| IV and IV rank | Prefer a positive IV-versus-realized premium or verified IV rank above 30; values above 50 represent a stronger premium regime. |
| Spread | `(ask - bid) / midpoint`. StockX retains the stricter below-5% hard gate; 5–10% is research-only. |

Massive Greeks are used when the option snapshot includes them. When an entitlement omits Greeks, StockX calculates Black–Scholes estimates and labels their source in the table. These values are snapshots, not constants.

## Corporate-event blocks

- Earnings must fall after expiration. A known earnings event inside the contract window plus one day rejects the contract.
- If a declared ex-dividend date falls before expiration, StockX compares remaining time value with the cash dividend for calls within 1% of spot. Time value no greater than the dividend triggers an early-assignment block.
- Missing earnings or dividend data remains visibly unverified; the system never claims that an unavailable calendar passed.

The [Options Industry Council covered-call guide](https://www.optionseducation.org/strategies/all-strategies/covered-call-buy-write) describes a neutral-to-modestly-bullish outlook, limited upside, share ownership, an acceptable liquidation strike, and assignment risk around ex-dividend dates. The [Cboe BXM methodology](https://cdn.cboe.com/api/global/us_indices/governance/BXM_Methodology.pdf) provides a well-known systematic buy/write benchmark, but it uses an index portfolio and scheduled near-term calls; it does not validate StockX's single-stock 0.15–0.30 delta or expected-move thresholds.

For that reason, top daily gainers are only a discovery pool. A covered call is eligible for display only after its own income gates pass, and it should ultimately be matched against actual share inventory, cost basis, willingness to sell at the strike, and dividend calendar. The current scanner must not be read as a recommendation to buy a top gainer solely to write a call.

## Covered-call recommendation weights

| Component | Points |
|---|---:|
| IV premium and verified IV rank | 20 |
| Expected-move and 1.5–2 ATR strike safety | 20 |
| Delta/assignment fit around 0.225 | 15 |
| RSI and upper-Bollinger timing | 15 |
| Spread, open interest, and volume | 15 |
| DTE fit for the selected horizon | 5 |
| Theta decay versus gamma risk | 5 |
| Income yield | 5 |

The eight components total 100 points and directly determine the displayed covered-call score and rating. Earnings overlap, dividend early-assignment risk, delta bounds, liquidity minimums, RSI below 40, and insufficient strike distance remain hard blocks; a high score cannot override them. Put selling retains its separate income-model weights.

## Local OPRA cache

Massive OPRA files are stored persistently under `data/massive_flatfiles/day_aggs` by default. A non-empty existing file is reused without contacting S3. Downloads use a temporary `.part` file followed by an atomic rename, so interrupted downloads cannot masquerade as valid cache entries.

Set a different disk location with:

```bash
MASSIVE_FLATFILE_CACHE_DIR=/path/to/large/disk/opra-cache
```

Inspect the cache:

```bash
stock-options cache-status
```

Runtime market data remains excluded from Git. Deleting the cache is optional and will cause future repricing runs to download the missing days again.

## Commands

Generate weekly wheel-leg scans:

```bash
stock-options scan --version short_term --strategy wheel --horizon weekly --universe combined --top-movers 50 --limit 20
```

Generate biweekly scans:

```bash
stock-options scan --version short_term --strategy wheel --horizon biweekly --universe combined --top-movers 50 --limit 20
```

Run independent weekly put and covered-call cohort tests:

```bash
stock-options backtest --version short_term --strategy wheel --horizon weekly --universe combined --start 2025-01-01 --end 2026-08-14 --top-movers 50 --limit 10 --rebalance-sessions 5 --exit-policy expiry
```

Replace `weekly` with `biweekly` for the 14-DTE profile.

## Validation requirements

- Compare weekly versus biweekly out of sample, not only by total return.
- Reconstruct actual historical option prices and reject contracts that fail actual delta, IV/HV, and liquidity gates.
- Model assignment and covered-call opportunity cost.
- Add historical earnings calendars and point-in-time index membership.
- Evaluate tax, dividends, early assignment, commissions, margin interest, and realistic bid/ask fills.
- Build a stateful wheel test before claiming performance for the combined wheel cycle.

## Initial synthetic pilot: January 2025–August 2026

The first screening test selected up to ten candidates from the top 50 positive daily movers and entered at the next session open. Options used synthetic IV equal to 1.15 times trailing realized volatility, so these results are for parameter rejection only.

| Leg | Horizon | Trades | Win rate | Average trade | Median trade | Profit factor | Modeled return | Max drawdown |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Cash-secured put | Weekly | 800 | 87.88% | 0.16% | 0.55% | 1.34 | 12.79% | -10.46% |
| Cash-secured put | Biweekly | 386 | 84.46% | -0.20% | 0.52% | 0.73 | -16.72% | -17.32% |
| Covered-call buy/write | Weekly | 794 | 65.24% | 1.72% | 1.69% | 2.08 | 136.97% | -16.50% |
| Covered-call buy/write | Biweekly | 784 | 66.45% | 3.04% | 3.12% | 2.33 | 123.71% | -14.67% |

Interpretation:

- Weekly puts survived the first proxy screen but require actual OPRA reconstruction. Their fifth-percentile trade lost roughly 3.0%, far larger than the median premium gain.
- Biweekly puts are rejected in their current form. The high win rate concealed a negative average and profit factor below one.
- The covered-call headline returns are primarily the selected momentum stocks. The same underlying shares averaged 1.96% weekly and 3.32% biweekly, while the buy/write returns averaged 1.72% and 3.04%. Selling the calls reduced average return by approximately 0.24 and 0.28 percentage points per trade.
- Covered calls may still reduce volatility or create useful income for an existing holding, but this test does not show incremental return over holding the selected stocks.
- SPY returned 35.06% over the pilot period. The modeled strategy returns are not directly comparable because of cohort sizing, survivorship bias, and synthetic options.
