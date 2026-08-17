# Stock Options Engine

An explainable, deterministic decision-support engine for single-stock analysis and daily options rotation. It supports cash-secured puts and bullish long calls across the combined S&P 500 and Nasdaq-100 universe.

## Current vertical slice

- Typed Python domain models
- Deterministic mock market/options provider
- Technical indicators and ten weighted put-selling signals
- Separate hard-risk warnings
- Ranked put candidates for 20-45 DTE
- CLI and unit tests
- React dashboard in `web/` with watchlist, chart, score breakdown, warnings, and candidates
- Strategy-specific Top-50 discovery across a cached 500+ stock universe
- Strategy-specific Top 10/20/25 cash-secured-put and bullish-call rankings
- Auditable daily JSON snapshots consumed by the `/scanner` dashboard

The app uses Massive as its preferred authenticated provider and Yahoo Finance as its fallback. Massive supplies stock aggregates/latest trades and option-chain snapshots with Greeks, implied volatility, volume, and open interest. Quote fields depend on the Massive subscription; when `last_quote` is absent, the scanner fills only bid/ask from Yahoo and labels the snapshot as a hybrid source.

## Run the engine

```bash
PYTHONPATH=src python3 -m stock_options.cli analyze AAPL
MASSIVE_API_KEY=your-key PYTHONPATH=src python3 -m stock_options.cli analyze AAPL --provider massive
PYTHONPATH=src python3 -m stock_options.cli analyze AAPL --provider yahoo
python3 -m unittest discover -s tests -v
```

## Run the daily scanners

```bash
source .venv/bin/activate
stock-options scan --strategy both --universe combined --top-movers 50 --limit 25
stock-options scan-matrix --provider auto --universe combined --top-movers 50 --limit 25
```

The dashboard's Standard horizon uses the V2 gate model. Weekly, biweekly,
monthly, and long-term tabs use the horizon-specific `short_term` gate model,
except monthly covered calls, which use the Massive-validated V3 model with a
25% annualized-yield score cap.
V1 remains available only for explicit comparison and is not used by the
dashboard. `./run.sh start` refreshes the Standard, Weekly, and Biweekly
sell-put snapshots before starting the API and dashboard.

Run the stricter v2 gate-first engine with:

```bash
stock-options scan --version v2 --strategy both --universe combined --top-movers 50 --limit 25
```

V2 methodology and data-quality rules are documented in [`docs/V2_Options_Engine_Strategy.md`](docs/V2_Options_Engine_Strategy.md).

Weekly and biweekly cash-secured-put/covered-call research is documented in [`docs/Weekly_Biweekly_Wheel_Strategy.md`](docs/Weekly_Biweekly_Wheel_Strategy.md).

The experimental covered-call V3 ranking model, annualized-yield normalization,
and display economics are documented in
[`docs/Covered_Call_V3_Strategy.md`](docs/Covered_Call_V3_Strategy.md).

The matrix scan loads current S&P 500 and Nasdaq-100 constituents and prepares one
shared market snapshot. It then produces distinct preliminary pools: controlled
bullish/neutral support setups for sell puts, momentum and relative-strength
leaders for long calls, and extended/near-resistance setups for covered calls.
The pools retain strategy membership while their union deduplicates histories,
earnings, dividends, and overlapping call-chain requests. A failed horizon is
reported independently and does not prevent the remaining snapshots from being
saved. If Massive fails for an entry, that entry falls back to Yahoo. Cached
snapshots are written under `data/scanner/`. Every strategy view supports Top
10/20/25 and shows Delta, Gamma, daily Theta, IV, liquidity, and gate status.

Provider responses are cached persistently under `data/scanner/cache/`. In one
matrix refresh, in-memory deduplication also ensures overlapping call horizons
share the same broad 5-120 DTE response and put horizons share the same 5-45 DTE
response per symbol. Stock and option snapshots use short configurable TTLs;
daily history uses a six-hour TTL. If a refresh fails, the last cached Massive
payload is retained and the scan is marked with a stale-cache warning.

While the API is running, it checks all dashboard snapshots every 30 seconds and
starts one shared background matrix refresh when the oldest snapshot is at least
10 minutes old. Scanner responses include refresh state, last-update time,
next-refresh time, and any refresh error. The dashboard polls normally every 30
seconds and every three seconds while a refresh is running.

## Backtest the Top 10 strategies

```bash
source .venv/bin/activate
stock-options backtest --strategy both --universe combined --start 2024-01-01 --end 2026-08-14 --top-movers 50 --limit 10 --rebalance-sessions 5
```

Use `--version v2` to test the v2 gates and exit rules. This remains a synthetic-options screening test until its selected trades are repriced from historical Massive options data.

The backtest uses point-in-time adjusted stock OHLCV, selects signals at the close, and enters at the next session open. Yahoo does not expose point-in-time historical option chains through yfinance, so the backtest models a `-0.20` delta 31-DTE put and a `0.625` delta 60-DTE call with Black-Scholes prices and trailing realized volatility. Positions are held to modeled expiration. Slippage and per-contract costs are included; historical spreads, open interest, IV rank, earnings dates, dividends, early assignment, and taxes are not. Portfolio returns use fixed initial-capital cohort sizing rather than reinvesting synthetic gains. Use `--put-iv-multiplier` and `--call-iv-multiplier` for volatility-cost sensitivity tests. Reports under `data/backtest/` are explicitly research proxies rather than executable-fill histories.

Use `stock-options reprice-massive REPORT.json` to replace proxy prices with actual Massive historical daily option OHLC. REST repricing is suitable for spot checks and caches downloaded bars under `data/historical_options/`. Full Top-10 runs should use Massive's bulk day-aggregate files; configure `MASSIVE_S3_ACCESS_KEY` and `MASSIVE_S3_SECRET_KEY` from the Massive dashboard to avoid thousands of throttled REST requests. The Options Starter history window is two years.

Pass `--source flatfiles` for bulk OPRA repricing. Daily files are cached under `data/massive_flatfiles/day_aggs/`; repeated exit-policy tests reuse the local data.

## Run the Yahoo market API

```bash
source .venv/bin/activate
stock-options-api
```

The API listens on `http://127.0.0.1:8000` by default. When `MASSIVE_API_KEY` is configured it tries Massive and automatically falls back to Yahoo when the plan returns an entitlement or rate-limit error. `GET /api/market` supplies watchlist quotes/history, `GET /api/analyze/AAPL` runs complete single-stock analysis, and `GET /api/scanner/{put_sell|long_call|covered_call}` serves cached rotation snapshots.

## Run the dashboard

```bash
cd web
cp .env.example .env.local
PATH=/Users/mathakkar/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:/opt/homebrew/bin:/usr/bin:/bin npm run dev
```

The explicit `PATH` uses the healthy Codex Node 24 runtime because the machine's current Homebrew Node installation references an unavailable ICU library.

The dashboard proxies market and analysis requests to the local Python API. Provider selection is configured once in the repository `.env`; the Python service tries Massive and falls back to Yahoo when strict mode is disabled. The dashboard's `/api/analyze/:symbol` route hydrates the full score, signal components, expected move, warnings, and ranked option candidates from that service.

Open `http://localhost:3001/scanner` for the daily rotation dashboard. Port 3001 is the local default because port 3000 is used by another development service on this workstation. The complete methodology and explanation guide is in `docs/StockX_Daily_Options_Rotation_Strategy.docx`.

## Run the complete local stack

The repository-level process manager starts the Python API and web dashboard with
`nohup`, records their PIDs, performs health checks, and writes logs under `.run/`.

```bash
./run.sh start
./run.sh status
./run.sh logs
./run.sh stop
./run.sh restart
```

The scanner dashboard exposes strategy-specific horizon tabs. Long calls support
Weekly, Biweekly, Monthly, and 60-90D views; cash-secured puts support Standard,
Weekly, and Biweekly views; covered calls support Weekly, Biweekly, and Monthly views.
`./run.sh start`, `./run.sh restart`, and `./run.sh scan-all` generate all eleven
strategy/horizon snapshots before serving the dashboard. The API then checks the
complete set every ten minutes and refreshes it when stale.

## Docker and AWS Lightsail

The production stack has separate API and dashboard images. The Massive API key
is supplied to the API container at runtime and is never copied into an image.

```bash
docker compose up --build
```

For Lightsail Container Service image publishing, runtime configuration, custom
domain, and HTTPS steps, see
[`infra/lightsail/README.md`](infra/lightsail/README.md). The deployment helper is
`./scripts/deploy-lightsail.sh`.

This project is a quantitative decision-support tool, not financial advice.
