# StockX Top-10 Strategy Backtest

Generated for the combined current S&P 500 and Nasdaq-100 universe, from January 1, 2024 through August 14, 2026.

## V2 actual historical option audit: entitled 2025–2026 subset

Massive OPRA S3 daily aggregates were used to reconstruct the v2 trades entered on or after January 1, 2025. The subscription returned `GetObject 403` for January 2024, so 2024 trades are excluded rather than approximated. Historical option REST aggregates are also outside the subscribed timeframe; the audit uses targeted S3 entry/holding-day files and Massive REST only for unadjusted underlying bars.

Actual contract selection re-applies the v2 hard gates after reconstructing entry IV and delta. It also uses unadjusted Massive stock prices so historical option strikes remain correct across splits. Historical bid/ask quotes, open interest, IV percentile, and earnings calendars remain unavailable and are not claimed as verified.

| Strategy | Exit policy | Requested | Gate-qualified | Coverage | Win rate | Average trade | Median trade | Modeled return | Max drawdown |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| V2 cash-secured puts | Expiry | 15 | 10 | 66.67% | 70.00% | 0.46% | 0.47% | 0.68% | -0.02% |
| V2 cash-secured puts | 50% / structural / 7 DTE | 15 | 10 | 66.67% | 60.00% | 0.05% | 0.37% | -0.01% | -0.26% |
| V2 long calls | Expiry | 10 | 5 | 50.00% | 40.00% | 35.11% | -4.90% | 3.77% | -8.32% |
| V2 long calls | +50% / -35% / 21 DTE | 10 | 5 | 50.00% | 60.00% | 32.38% | 65.80% | 15.63% | -6.81% |

The ten actual puts had entry deltas from -0.138 to -0.113 and produced seven expiry winners. Expiry outperformed the proposed managed rule: four structural exits reduced managed win rate and average return. On this evidence, the structural threshold is too sensitive and should not replace expiry/7-DTE management without a larger walk-forward test.

Only five actual calls passed every reconstructable v2 gate, all from the November 24, 2025 entry cohort. Expiry returns ranged from -97.51% to +148.42%; managed returns ranged from -77.71% to +134.44%. The averages are therefore not evidence of an edge. A single five-trade cohort cannot validate the breakout rule, management policy, or reported portfolio return.

The audit cached 290 targeted OPRA market days using 965 MB. Repeat runs over these dates reuse the local files.

## V2 gate-first research result

The v2 engine was run over the full period with the top 10 candidates selected from the 50 largest positive daily movers. V2 targets -0.15 delta / 35-DTE puts and 0.625 delta / 75-DTE calls. These first-pass results still use synthetic option prices; they test point-in-time stock setup logic and exit behavior, not executable historical option fills.

| Strategy | Exit policy | Signal cohorts | Trades | Win rate | Average trade | Median trade | Profit factor | Modeled return | Max drawdown |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| V2 cash-secured puts | Expiry | 21 | 24 | 75.00% | -0.95% | 0.46% | 0.31 | -3.86% | -4.14% |
| V2 cash-secured puts | 50% / structural / 7 DTE | 21 | 24 | 83.33% | 0.12% | 0.30% | 1.66 | 0.74% | -0.32% |
| V2 long calls | Expiry | 3 | 30 | 36.67% | 3.49% | -88.07% | 1.06 | 1.01% | -3.06% |
| V2 long calls | +50% / -35% / 21 DTE | 3 | 30 | 40.00% | 1.92% | -37.66% | 1.08 | 0.56% | -1.42% |

The v2 put gates are highly selective: only 24 trades were produced across 21 cohorts. Holding the synthetic puts to expiry remained negatively skewed—the 75% win rate concealed an average loss and 0.31 profit factor. Removing the premium stop and using the structural/target exit changed the synthetic result to a small positive return with four structural exits and 20 profit-target exits. The sample is too small to validate the apparent 2.43 cohort Sharpe.

The v2 call gate fired on only three dates, with 10 trades on each date. Expiry calls had a -88.07% median even though the average was positive; a few gains of roughly 300%–483% drove the mean. The 1.06–1.08 profit factors are too close to break-even, and the three-cohort sample provides no evidence of robustness. V2 therefore does not rescue the long-call strategy yet.

SPY returned 69.21% during the same interval. This is not a direct capital-allocation comparison because v2 often held no position, but it emphasizes that neither sparse strategy currently justifies deployment.

## Actual historical option results: January–June 2025

These results replace synthetic option prices with Massive OPRA daily aggregate files. Contract selection used actual entry-day prices to target -0.20 put delta or 0.625 call delta within the scanner's real DTE windows.

| Strategy | Exit policy | Coverage | Trades | Win rate | Average trade | Portfolio model | Max drawdown |
|---|---|---:|---:|---:|---:|---:|---:|
| Cash-secured puts | Expiry | 83.0% | 166 | 75.90% | -0.18% | 3.63% | -8.37% |
| Cash-secured puts | Managed | 83.0% | 166 | 31.33% | -2.99% | -38.74% | -40.60% |
| Long calls | Expiry | 77.5% | 124 | 37.90% | -12.36% | -14.35% | -71.66% |
| Long calls | Managed | 77.5% | 124 | 28.23% | -23.17% | Risk budget exhausted | -100.00% |

The selected contracts closely matched their targets: median entry delta was -0.201 for puts and 0.624 for calls; median entry IV was 38.8% and 45.3%, respectively. The managed rules failed because stops dominated: 113 of 166 puts and 87 of 124 calls stopped out. These actual-price results reject the current long-call strategy and reject the current 50%-target/stop management rules. Expiry-held puts warrant further research but produced only a small portfolio gain and a slightly negative average trade return.

## Executive result

| Strategy | IV assumption | Trades | Win rate | Median trade | Modeled return | Annualized | Max drawdown | SPY |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Cash-secured puts | 1.15× 20-day realized volatility | 1,270 | 87.80% | 1.43% | 27.28% | 9.65% | -6.70% | 69.21% |
| Long calls, low-cost case | 1.05× 20-day realized volatility | 1,230 | 44.39% | -28.05% | 496.74% | 97.88% | -28.76% | 69.21% |
| Long calls, higher-cost case | 1.50× 20-day realized volatility | 1,230 | 37.97% | -40.35% | 43.04% | 14.66% | -89.18% | 69.21% |

## Exit-management comparison

| Strategy | Exit policy | Win rate | Modeled return | Annualized | Max drawdown |
|---|---|---:|---:|---:|---:|
| Cash-secured puts | Hold to expiry | 87.80% | 27.28% | 9.65% | -6.70% |
| Cash-secured puts | 50% target / 100%-credit stop / 7-DTE exit | 75.51% | 5.52% | 2.07% | -3.76% |
| Long calls | Hold to expiry | 44.39% | 496.74% | 97.88% | -28.76% |
| Long calls | 50% target / 50% stop / 14-DTE exit | 47.97% | 16.64% | 6.06% | -41.39% |

The managed put rule reduced drawdown but surrendered most of the modeled premium return. It closed 944 trades at the profit target, 296 at the stop, and 30 at the time exit. Managed calls closed 558 at the target, 596 at the stop, and 76 at the time exit. The call drawdown remained unacceptable and the result still depends on synthetic IV.

The put proxy is comparatively stable but underperformed buy-and-hold SPY during this strongly bullish period. The call result is not robust: a plausible change in assumed IV changes the modeled return by more than 450 percentage points. We should not treat the call result as validated until point-in-time option quotes and IV are available.

## Test design

- At each weekly signal close, rank the 50 largest positive one-day movers and retain the top 10 strategy scores.
- Enter at the next trading session's open, preventing same-close lookahead.
- Model a -0.20 delta, 31-DTE cash-secured put or a 0.625 delta, 60-DTE long call.
- Price the option with Black-Scholes and trailing 20-day realized volatility.
- Hold the modeled contract to expiration.
- Apply 2.5% premium slippage and $1.30 round-trip cost per contract.
- Size overlapping weekly cohorts from a fixed initial-capital risk budget; do not reinvest synthetic gains.

## Material limitations

1. Yahoo/yfinance provides historical underlying prices and access to current option chains, but it does not provide the point-in-time historical chains needed to reproduce old contract selection and fills.
2. The full period uses today's index constituent list, so results contain survivorship bias.
3. Historical option IV, skew, bid/ask spreads, open interest, volume, earnings dates, dividends, assignment, taxes, and margin interest are excluded.
4. Holding to expiration is a test rule, not yet a validated exit policy.
5. Black-Scholes is a modeling approximation. The call sensitivity result shows that option-cost assumptions dominate the outcome.
6. Massive historical option access is enabled for the tested 2025–2026 subset. January 2024 OPRA `GetObject` and historical option REST aggregates returned timeframe-entitlement 403 responses. OPRA daily flat files contain OHLCV but not bid/ask quotes or open interest; those historical liquidity gates remain unverified without a quotes/OI dataset.

## Interpretation and next decision

- Continue researching the put strategy. Its proxy profit factor was 2.13 and win rate was high, but its 27.28% modeled return lagged SPY's 69.21% return. Compare it against lower-volatility and bearish periods before drawing conclusions.
- Do not approve the long-call strategy from the low-IV result. The higher-cost case had a 0.29 cohort Sharpe, 1.06 profit factor, and -89.18% maximum drawdown.
- Acquire historical option aggregates/quotes and reconstruct point-in-time chains before evaluating real option performance. Massive documents historical option OHLC aggregates by contract, but plan entitlement and chain reconstruction requirements must be confirmed.
- Add walk-forward tests, historical membership, earnings exclusions, and management exits such as profit targets and time stops.

## Reproduction

```text
stock-options backtest --strategy both --universe combined --start 2024-01-01 --end 2026-08-14 --top-movers 50 --limit 10 --rebalance-sessions 5

stock-options backtest --strategy long_call --universe combined --start 2024-01-01 --end 2026-08-14 --top-movers 50 --limit 10 --rebalance-sessions 5 --call-iv-multiplier 1.50

stock-options backtest --strategy both --universe combined --start 2024-01-01 --end 2026-08-14 --top-movers 50 --limit 10 --rebalance-sessions 5 --exit-policy managed

stock-options backtest --version v2 --strategy both --universe combined --start 2024-01-01 --end 2026-08-14 --top-movers 50 --limit 10 --rebalance-sessions 5 --exit-policy both

stock-options reprice-massive data/backtest/put_sell_v2_combined_2024-01-01_2026-08-14_top10_expiry_ivx1p15.json --source flatfiles --exit-policy both --trade-start 2025-01-01

stock-options reprice-massive data/backtest/long_call_v2_combined_2024-01-01_2026-08-14_top10_expiry_ivx1p05.json --source flatfiles --exit-policy both --trade-start 2025-01-01
```

Detailed JSON and trade-level CSV reports are stored in `data/backtest/`.

## Data references

- [yfinance Ticker documentation](https://ranaroussi.github.io/yfinance/reference/api/yfinance.Ticker.html)
- [Massive historical option aggregate bars](https://massive.com/docs/rest/options/aggregates/custom-bars)

This is a research simulation, not financial advice or a representation of executable historical fills.
