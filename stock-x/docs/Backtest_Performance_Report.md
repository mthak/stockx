# Options Strategy Backtest Performance Report

Generated: August 15, 2026

## Executive summary

The weekly cash-secured put proxy is the strongest tested short-put variant. It returned 12.79% in the original model with a 1.339 profit factor, although its 10.46% maximum drawdown and synthetic-option assumptions require validation against actual OPRA prices. Biweekly and standard 35-DTE short puts were unprofitable.

A separate long-call matrix now supports weekly, biweekly, monthly, and 60-90 DTE contracts. Initial OPRA pilot repricing proves that contract selection and managed exits work, but only two to four trades were reconstructed per horizon. Those pilot figures are implementation validation, not strategy evidence. The full proxy matrix was also affected by Yahoo rate limiting during its normalized rerun and must be repeated from one cached equity dataset before publishing comparative portfolio returns.

## Test definition

| Item | Setting |
|---|---|
| Period | January 1, 2025 through August 14, 2026 |
| Universe | Combined current S&P 500 and Nasdaq-100 constituents |
| Discovery | Top 50 movers; up to 10 selected candidates |
| Rebalance interval | 5 market sessions |
| Benchmark return | SPY +35.06% |
| Weekly put | 5-9 DTE; target 7 DTE |
| Biweekly put | 10-18 DTE; target 14 DTE |
| Standard put | Target 35 DTE and -0.15 delta |
| Standard long call | Target 75 DTE and +0.625 delta |
| Weekly long call | 7-14 DTE; target 10 DTE and +0.625 delta |
| Biweekly long call | 14-25 DTE; target 21 DTE and +0.625 delta |
| Monthly long call | 25-45 DTE; target 35 DTE and +0.625 delta |
| Long-term call | 60-90 DTE; target 75 DTE and +0.625 delta |
| Proxy pricing | Black-Scholes using trailing 20-day realized volatility |
| Trading frictions | 2.5% modeled slippage and $1.30 round-trip cost per contract |

The proxy backtest uses the current constituent list across the historical period, which creates survivorship bias. It does not reconstruct historical bid/ask quotes, liquidity, IV rank, earnings calendars, early assignment, dividends, taxes, or margin interest.

## Selling puts: normalized proxy results

| Horizon | Exit policy | Trades | Win rate | Average trade | Median trade | Profit factor | Modeled portfolio | Annualized | Maximum drawdown |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Weekly, 7 DTE | Expiry | 800 | 87.88% | +0.1599% | +0.5485% | 1.339 | **+12.79%** | +7.74% | -10.46% |
| Weekly, 7 DTE | Managed | 800 | 83.75% | -0.0450% | +0.3763% | 0.906 | **-3.60%** | -2.24% | -15.98% |
| Biweekly, 14 DTE | Expiry | 386 | 84.46% | -0.1983% | +0.5221% | 0.729 | **-16.72%** | -10.71% | -17.32% |
| Biweekly, 14 DTE | Managed | 386 | 86.79% | -0.0413% | +0.3504% | 0.902 | **-13.39%** | -8.52% | -14.63% |
| Standard, 35 DTE | Expiry | 9 | 66.67% | -3.3121% | +0.3522% | 0.097 | **-6.31%** | -3.95% | -6.57% |
| Standard, 35 DTE | Managed | 9 | 55.56% | -0.2244% | +0.2015% | 0.476 | **-0.53%** | -0.33% | -0.65% |

Managed weekly and biweekly positions take a 50% premium profit or exit with two DTE remaining. Managed standard puts use a 50% profit target, a structural-break exit, and a seven-DTE time exit.

### Put interpretation

1. Weekly expiry is the only proxy configuration with positive expectancy and a profit factor above 1.
2. The weekly management rule turns a positive expiry result negative and increases drawdown. It appears to close recoverable positions too early without imposing an effective premium-based loss limit.
3. Biweekly puts demonstrate why win rate is insufficient: more than 84% of trades win, but the losing tail overwhelms the collected premiums.
4. The 35-DTE V2 gates produced only nine trades. Both standard-put results are too sparse for strategy selection, even though the managed rule reduced the modeled loss.
5. Every put configuration underperformed SPY over the test period.

## Buying calls: normalized proxy results

| Horizon | Exit policy | Trades | Win rate | Average trade | Median trade | Profit factor | Modeled portfolio | Annualized | Maximum drawdown |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Weekly, 10 DTE | Rerun required | - | - | - | - | - | - | - | - |
| Biweekly, 21 DTE | Rerun required | - | - | - | - | - | - | - | - |
| Monthly, 35 DTE | Rerun required | - | - | - | - | - | - | - | - |
| Long term, 75 DTE | Rerun required | - | - | - | - | - | - | - | - |
| Standard, 75 DTE | Expiry | 10 | 50.00% | +95.5373% | +63.1368% | 4.515 | **+9.23%** | +5.61% | 0.00% |
| Standard, 75 DTE | Managed | 10 | 80.00% | +52.4330% | +60.6286% | 6.530 | **+5.06%** | +3.10% | 0.00% |

Managed standard calls use a 50% profit target, 35% premium stop, and 21-DTE time exit.

### Call interpretation

1. The older standard V2 calls came from only one signal date. The reported profit factors and zero drawdown are therefore highly unstable.
2. The expiry model produced a larger portfolio gain than the managed model, while management raised the win rate and reduced average trade return.
3. The new matrix supplies a distinct 25-45 DTE monthly definition instead of calling the existing 75-DTE strategy monthly.
4. Both call configurations materially underperformed SPY, and synthetic Black-Scholes prices can differ substantially from actual option quotes.

### Short-term call OPRA pilot

The first five requested proxy slots per horizon were sent through the Massive flat-file repricer. Missing contracts reduce the final samples further.

| Horizon | Exit | Requested | Repriced | Coverage | Win rate | Average trade | Median trade | Modeled portfolio | Maximum drawdown |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Weekly, 10 DTE | Expiry | 5 | 3 | 60% | 66.67% | +75.0953% | +30.8768% | +51.07% | -6.50% |
| Weekly, 10 DTE | Managed | 5 | 3 | 60% | 66.67% | +20.7139% | +25.7444% | +72.20% | -10.05% |
| Biweekly, 21 DTE | Expiry | 5 | 3 | 60% | 100.00% | +215.4185% | +215.4113% | +215.42% | 0.00% |
| Biweekly, 21 DTE | Managed | 5 | 3 | 60% | 66.67% | +23.1102% | +53.2180% | +23.11% | 0.00% |
| Monthly, 35 DTE | Expiry | 5 | 4 | 80% | 25.00% | -55.5762% | -96.6227% | -55.58% | -55.58% |
| Monthly, 35 DTE | Managed | 5 | 4 | 80% | 75.00% | +37.9538% | +48.0183% | +37.95% | 0.00% |
| Long term, 75 DTE | Expiry | 5 | 2 | 40% | 0.00% | -69.6530% | -69.6530% | -69.65% | -69.65% |
| Long term, 75 DTE | Managed | 5 | 2 | 40% | 100.00% | +53.4710% | +53.4710% | +53.47% | 0.00% |

These values are intentionally not ranked. With two to four observations, a single option dominates an entire row. The pilot only establishes that each DTE window can select and reprice an OPRA contract and execute its configured exit rules.

## Actual Massive OPRA validation available today

These results use historical option day aggregates rather than synthetic option prices. Coverage is incomplete and sample sizes are very small.

| Strategy | Exit | Requested | Repriced | Coverage | Win rate | Average trade | Median trade | Modeled portfolio | Maximum drawdown |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Standard short put | Expiry | 15 | 10 | 66.67% | 70.00% | +0.4560% | +0.4676% | **+0.68%** | -0.02% |
| Standard short put | Managed | 15 | 10 | 66.67% | 60.00% | +0.0499% | +0.3695% | **-0.01%** | -0.26% |
| Standard long call | Expiry | 10 | 5 | 50.00% | 40.00% | +35.1083% | -4.8964% | **+3.77%** | -8.32% |
| Standard long call | Managed | 10 | 5 | 50.00% | 60.00% | +32.3815% | +65.7967% | **+15.63%** | -6.81% |

Actual OPRA validation currently exists only for the standard strategies. Five repriced calls and ten repriced puts are not enough to establish statistical significance.

## Overall ranking and confidence

| Rank | Configuration | Current assessment | Confidence |
|---:|---|---|---|
| 1 | Weekly put, expiry | Best repeatable proxy result; requires actual OPRA reconstruction and tail-risk tests | Medium-low |
| 2 | Standard 75-DTE call, managed | Promising actual and proxy result, but driven by extremely few trades | Very low |
| 3 | Standard put, managed | Near-flat actual result; proxy remains negative | Very low |
| 4 | Biweekly put variants | High win rate but negative expectancy | Medium-low evidence of rejection |
| - | Weekly/biweekly/monthly/long-term calls | Engine and OPRA pilot complete; reproducible full-matrix run still required | Very low |

## Recommended next tests

1. Reprice weekly and biweekly short puts from the locally cached Massive OPRA files.
2. Test weekly put loss controls independently: 2x/3x premium stops, underlying support breach, delta threshold, rolling, and no forced two-DTE exit.
3. Cache a single complete equity dataset and rerun every long-call horizon from that identical input, avoiding Yahoo rate-limit drift.
4. Expand OPRA repricing to substantially more independent signal cohorts before accepting any call result.
5. Add capital-allocation constraints, overlapping-position exposure, commissions, assignment, and tax assumptions before comparing the strategy directly with SPY.

## Result artifacts

- `data/backtest/put_sell_short_term_weekly_combined_2025-01-01_2026-08-14_top10_expiry_ivx1p15.json`
- `data/backtest/put_sell_short_term_weekly_combined_2025-01-01_2026-08-14_top10_managed_ivx1p15.json`
- `data/backtest/put_sell_short_term_biweekly_combined_2025-01-01_2026-08-14_top10_expiry_ivx1p15.json`
- `data/backtest/put_sell_short_term_biweekly_combined_2025-01-01_2026-08-14_top10_managed_ivx1p15.json`
- `data/backtest/put_sell_v2_combined_2025-01-01_2026-08-14_top10_expiry_ivx1p15.json`
- `data/backtest/put_sell_v2_combined_2025-01-01_2026-08-14_top10_managed_ivx1p15.json`
- `data/backtest/long_call_v2_combined_2025-01-01_2026-08-14_top10_expiry_ivx1p05.json`
- `data/backtest/long_call_v2_combined_2025-01-01_2026-08-14_top10_managed_ivx1p05.json`
- `data/backtest/actual/put_sell_v2_combined_2024-01-01_2026-08-14_top10_expiry_ivx1p15_2025-01-01_end_massive_expiry.json`
- `data/backtest/actual/put_sell_v2_combined_2024-01-01_2026-08-14_top10_expiry_ivx1p15_2025-01-01_end_massive_managed.json`
- `data/backtest/actual/long_call_v2_combined_2024-01-01_2026-08-14_top10_expiry_ivx1p05_2025-01-01_end_massive_expiry.json`
- `data/backtest/actual/long_call_v2_combined_2024-01-01_2026-08-14_top10_expiry_ivx1p05_2025-01-01_end_massive_managed.json`
- `data/backtest/actual/long_call_short_term_weekly_combined_2025-01-01_2026-08-14_top10_expiry_ivx1p05_massive_expiry.json`
- `data/backtest/actual/long_call_short_term_weekly_combined_2025-01-01_2026-08-14_top10_expiry_ivx1p05_massive_managed.json`
- `data/backtest/actual/long_call_short_term_biweekly_combined_2025-01-01_2026-08-14_top10_expiry_ivx1p05_massive_expiry.json`
- `data/backtest/actual/long_call_short_term_biweekly_combined_2025-01-01_2026-08-14_top10_expiry_ivx1p05_massive_managed.json`
- `data/backtest/actual/long_call_short_term_monthly_combined_2025-01-01_2026-08-14_top10_expiry_ivx1p05_massive_expiry.json`
- `data/backtest/actual/long_call_short_term_monthly_combined_2025-01-01_2026-08-14_top10_expiry_ivx1p05_massive_managed.json`
- `data/backtest/actual/long_call_short_term_long_term_combined_2025-01-01_2026-08-14_top10_expiry_ivx1p05_massive_expiry.json`
- `data/backtest/actual/long_call_short_term_long_term_combined_2025-01-01_2026-08-14_top10_expiry_ivx1p05_massive_managed.json`
