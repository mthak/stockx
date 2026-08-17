"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

type Strategy = "put_sell" | "long_call" | "covered_call";
type Universe = "combined" | "sp500" | "nasdaq100";
type Horizon = "standard" | "weekly" | "biweekly" | "monthly" | "long_term";
type Metrics = {
  symbol: string; universes: string[]; price: number; daily_change: number; return_5d: number; return_20d: number;
  relative_strength_20d: number; rsi: number; support: number; average_dollar_volume: number; gap_percent: number;
};
type Candidate = {
  rank: number; strategy: Strategy; metrics: Metrics; score: number; rating: string; iv_rank: number | null;
  iv_history_samples: number; iv_to_realized: number; earnings_in_days: number | null; warnings: string[];
  components: Record<string, number>;
  strategy_version?: string; gates_passed?: boolean; gate_failures?: string[]; data_quality?: string[];
  expected_move?: number | null; expected_lower_bound?: number | null;
  contract: { expiration: string; strike: number; bid: number; ask: number; premium: number; delta: number; gamma?: number | null; theta?: number | null; vega?: number | null; greeks_source?: string; iv: number; open_interest: number; volume: number; spread_ratio: number; dte: number; breakeven: number; return_on_cash: number | null };
};
type ScanPayload = {
  strategy: Strategy; universe: Universe; source: string; generated_at: string; market_date: string; universe_size: number;
  discovery_count: number; evaluated_count: number; requested_limit: number; movers: Metrics[]; candidates: Candidate[]; warnings: string[];
  gate_rejections?: Record<string, number>; watchlist?: Candidate[];
  refresh?: { refreshing: boolean; stale: boolean; last_updated: string | null; refresh_started_at: string | null; next_refresh_at: string | null; interval_seconds: number; error: string | null };
};

const percent = (value: number, digits = 1) => `${value >= 0 ? "+" : ""}${(value * 100).toFixed(digits)}%`;
const universeLabel = (value: Universe) => value === "combined" ? "S&P 500 + Nasdaq-100" : value === "sp500" ? "S&P 500" : "Nasdaq-100";

export default function ScannerPage() {
  const [strategy, setStrategy] = useState<Strategy>("put_sell");
  const [universe, setUniverse] = useState<Universe>("combined");
  const [horizon, setHorizon] = useState<Horizon>("standard");
  const [limit, setLimit] = useState(20);
  const [payload, setPayload] = useState<ScanPayload | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "empty" | "error">("loading");
  const [message, setMessage] = useState("Loading daily scanner snapshot…");

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = async () => {
      try {
        const response = await fetch(`/api/scanner/${strategy}?universe=${universe}&limit=${limit}&horizon=${horizon}`, { cache: "no-store", signal: controller.signal });
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || "Unable to load scanner snapshot");
        setPayload(body as ScanPayload);
        setState("ready");
        timer = setTimeout(load, body.refresh?.refreshing ? 3000 : 30000);
      } catch (caught) {
        const error = caught as Error;
        if (error.name === "AbortError") return;
        setPayload(null);
        setMessage(error.message);
        setState(error.message.includes("No ") ? "empty" : "error");
        timer = setTimeout(load, 30000);
      }
    };
    load();
    return () => { controller.abort(); if (timer) clearTimeout(timer); };
  }, [strategy, universe, limit, horizon]);

  const limits = [10, 20, 25];
  const incomeStrategy = strategy === "put_sell" || strategy === "covered_call";
  const horizonOptions: { value: Horizon; label: string }[] = strategy === "long_call"
    ? [{ value: "standard", label: "Standard" }, { value: "weekly", label: "Weekly" }, { value: "biweekly", label: "Biweekly" }, { value: "monthly", label: "Monthly" }, { value: "long_term", label: "60–90D" }]
    : strategy === "covered_call"
      ? [{ value: "weekly", label: "Weekly" }, { value: "biweekly", label: "Biweekly" }, { value: "monthly", label: "Monthly" }]
      : [{ value: "standard", label: "Standard" }, { value: "weekly", label: "Weekly" }, { value: "biweekly", label: "Biweekly" }];
  const displayCandidates = payload?.candidates.length ? payload.candidates : payload?.watchlist || [];
  const showingWatchlist = !!payload && !payload.candidates.length && displayCandidates.length > 0;
  const scanCommand = horizon === "standard"
    ? `./run.sh scan ${strategy} standard ${universe}`
    : `./run.sh scan ${strategy} ${horizon} ${universe}`;
  const lastUpdated = payload?.refresh?.last_updated || payload?.generated_at;
  const updateLabel = lastUpdated ? new Date(lastUpdated).toLocaleString() : "not yet updated";

  return <main className="scanner-page">
    <header className="topbar">
      <Link className="brand" href="/"><span className="brand-mark">SX</span><span>Stock<span className="accent">X</span><small>Options intelligence</small></span></Link>
      <nav className="product-nav"><Link href="/">Single-stock analysis</Link><Link className="active" href="/scanner">Daily scanners</Link></nav>
      <div className="top-actions"><span className={`demo-pill feed-${state === "ready" ? "live" : state}`}>{state === "ready" ? payload?.refresh?.refreshing ? "Updating scanner data…" : `Updated ${updateLabel}` : state === "loading" ? "Loading snapshot…" : "Scanner attention"}</span><div className="avatar">MT</div></div>
    </header>

    <section className="scanner-shell">
      <div className="scanner-hero">
        <div><div className="eyebrow">DAILY OPTIONS ROTATION</div><h1>Momentum discovery. Strategy-specific selection.</h1><p>Top 50 daily gainers are the starting pool—not the trade signal. The engine applies trend, premium/value, entry, liquidity, contract-fit, and event-risk rules before ranking candidates.</p></div>
        <div className="scanner-controls">
          <div className="control-group"><span>Strategy</span><div className="segmented"><button className={strategy === "put_sell" ? "active" : ""} onClick={() => { if (strategy !== "put_sell") { setState("loading"); setLimit(20); if (horizon === "monthly" || horizon === "long_term") setHorizon("standard"); setStrategy("put_sell"); } }}>Sell puts</button><button className={strategy === "long_call" ? "active" : ""} onClick={() => { if (strategy !== "long_call") { setState("loading"); setLimit(20); setStrategy("long_call"); } }}>Buy calls</button><button className={strategy === "covered_call" ? "active" : ""} onClick={() => { if (strategy !== "covered_call") { setState("loading"); setLimit(20); if (horizon === "standard" || horizon === "long_term") setHorizon("weekly"); setStrategy("covered_call"); } }}>Covered calls</button></div></div>
          <div className="control-group"><span>Horizon</span><div className="segmented">{horizonOptions.map((option) => <button key={option.value} className={horizon === option.value ? "active" : ""} onClick={() => { setState("loading"); setHorizon(option.value); }}>{option.label}</button>)}</div></div>
          <div className="control-group"><span>Universe</span><select value={universe} onChange={(event) => { setState("loading"); setUniverse(event.target.value as Universe); }}><option value="combined">S&P 500 + Nasdaq-100</option><option value="sp500">S&P 500</option><option value="nasdaq100">Nasdaq-100</option></select></div>
          <div className="control-group"><span>Show</span><div className="segmented">{limits.map((value) => <button className={limit === value ? "active" : ""} onClick={() => { if (limit !== value) { setState("loading"); setLimit(value); } }} key={value}>Top {value}</button>)}</div></div>
        </div>
      </div>

      {state !== "ready" || !payload ? <div className={`scanner-state ${state}`}><strong>{state === "loading" ? "Loading the latest scan…" : state === "empty" ? "Daily scan has not been generated" : "Scanner API is unavailable"}</strong><p>{state === "loading" ? "Reading the cached deterministic snapshot." : message}</p>{state === "empty" && <code>{scanCommand}</code>}</div> : <>
        <div className="scanner-stats">
          <div><span>Market date</span><strong>{payload.market_date}</strong><small>{payload.refresh?.refreshing ? `Updating now · last ${updateLabel}` : `Updated ${updateLabel}`}</small></div>
          <div><span>Universe</span><strong>{payload.universe_size}</strong><small>{universeLabel(payload.universe)} securities</small></div>
          <div><span>Discovery pool</span><strong>{payload.discovery_count}</strong><small>Top daily gainers</small></div>
          <div><span>Chains evaluated</span><strong>{payload.evaluated_count}</strong><small>Symbols with usable expirations</small></div>
          <div><span>{showingWatchlist ? "Near matches" : "Displayed"}</span><strong>{displayCandidates.length}</strong><small>{showingWatchlist ? "Not trade-eligible" : strategy === "put_sell" ? "Cash-secured puts" : strategy === "covered_call" ? "Covered calls · shares required" : "Bullish long calls"}</small></div>
        </div>

        <article className="panel scanner-results">
          <div className="panel-head"><div><span>RANKED ROTATION</span><h2>{strategy === "put_sell" ? "Put-selling candidates" : strategy === "covered_call" ? "Covered-call candidates" : "Bullish call candidates"}</h2></div><div className="liquidity-note"><i /> {payload.source.replaceAll("_", " ")} · {payload.source.includes("v1") ? "standard ranked score" : "gate-first score"}</div></div>
          {!payload.candidates.length && <div className="scanner-state empty near-match-state"><strong>{showingWatchlist ? `0 eligible — showing ${displayCandidates.length} closest contracts` : "No contracts passed every hard gate"}</strong><p>{Object.entries(payload.gate_rejections || {}).slice(0, 5).map(([reason, count]) => `${reason.replaceAll("_", " ")} (${count})`).join(" · ") || "No usable option contracts were returned."}</p>{showingWatchlist && <small>Research watchlist only; every failed gate remains visible in the table.</small>}</div>}
          {!!displayCandidates.length && <div className="table-wrap"><table className="scanner-table"><thead><tr><th>#</th><th>Symbol</th><th>Daily / 20D</th><th>Score</th><th>Expiration</th><th>Strike</th><th>{incomeStrategy ? "Credit" : "Debit"}</th><th>Delta</th><th>Gamma</th><th>Theta/day</th><th>IV / RV</th><th>IV rank</th><th>Open interest</th><th>{incomeStrategy ? "Yield" : "Break-even"}</th><th>{showingWatchlist ? "Failed gates" : "Risk"}</th></tr></thead><tbody>{displayCandidates.map((candidate) => <tr key={`${candidate.metrics.symbol}-${candidate.contract.expiration}-${candidate.contract.strike}`}>
            <td><span className={`rank rank-${candidate.rank}`}>{candidate.rank}</span></td><td><strong>{candidate.metrics.symbol}</strong><small>{candidate.metrics.universes.join(" · ")}</small></td>
            <td><strong className={candidate.metrics.daily_change >= 0 ? "up" : "down"}>{percent(candidate.metrics.daily_change)}</strong><small>{percent(candidate.metrics.return_20d)} 20D</small></td>
            <td title={Object.entries(candidate.components || {}).map(([name, points]) => `${name.replaceAll("_", " ")}: ${points.toFixed(1)} pts`).join("\n")}><strong className="contract-score">{candidate.score.toFixed(0)}</strong><small>{candidate.rating} · weighted</small></td><td><strong>{candidate.contract.expiration}</strong><small>{candidate.contract.dte} DTE</small></td>
            <td><strong>${candidate.contract.strike.toFixed(2)}</strong><small>Support ${candidate.metrics.support.toFixed(2)}</small></td><td><strong>${candidate.contract.premium.toFixed(2)}</strong><small>{(candidate.contract.spread_ratio * 100).toFixed(1)}% spread</small></td>
            <td><strong>{candidate.contract.delta.toFixed(3)}</strong><small>{candidate.contract.greeks_source?.replaceAll("_", " ") || "source unknown"}</small></td><td>{candidate.contract.gamma == null ? "N/A" : candidate.contract.gamma.toFixed(4)}</td><td>{candidate.contract.theta == null ? "N/A" : <strong>{candidate.contract.theta.toFixed(3)}</strong>}</td><td><strong>{candidate.iv_to_realized.toFixed(2)}×</strong><small>{(candidate.contract.iv * 100).toFixed(1)}% IV</small></td><td>{candidate.iv_rank == null ? <><strong>N/A</strong><small>{candidate.iv_history_samples}/20 samples</small></> : <strong>{candidate.iv_rank.toFixed(0)}%</strong>}</td>
            <td>{candidate.contract.open_interest.toLocaleString()}</td><td>{incomeStrategy ? <><strong>{candidate.contract.return_on_cash?.toFixed(2)}%</strong><small>${candidate.contract.breakeven.toFixed(2)} B/E</small></> : <strong>${candidate.contract.breakeven.toFixed(2)}</strong>}</td><td>{candidate.gate_failures?.length ? <span className="risk-flag" title={candidate.gate_failures.map((reason) => reason.replaceAll("_", " ")).join("; ")}>{candidate.gate_failures.length} failed</span> : candidate.warnings.length ? <span className="risk-flag" title={candidate.warnings.join(" ")}>Review</span> : <span className="risk-clear">Clear</span>}</td>
          </tr>)}</tbody></table></div>}
        </article>

        <article className="panel movers-panel"><div className="panel-head"><div><span>DISCOVERY UNIVERSE</span><h2>Top {payload.movers.length} daily gainers</h2></div><small>Used as input; not automatic trade recommendations</small></div><div className="mover-grid">{payload.movers.map((mover, index) => <div className="mover-card" key={mover.symbol}><span>{index + 1}</span><div><strong>{mover.symbol}</strong><small>${mover.price.toFixed(2)} · RSI {mover.rsi.toFixed(0)}</small></div><div><strong className="up">{percent(mover.daily_change)}</strong><small>{percent(mover.return_5d)} 5D</small></div></div>)}</div></article>
      </>}
    </section>
  </main>;
}
