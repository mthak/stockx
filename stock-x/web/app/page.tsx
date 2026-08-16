"use client";

import { useEffect, useMemo, useState } from "react";
import { ANALYSES, hydrateWithLiveAnalysis, hydrateWithLiveMarket, type Analysis, type LiveAnalysisPayload, type LiveMarketSymbol } from "@/lib/demo-data";

const PERIOD_POINTS = { "1M": 24, "3M": 48, "6M": 72 } as const;
type Period = keyof typeof PERIOD_POINTS;

function Sparkline({ analysis }: { analysis: Analysis }) {
  const points = analysis.prices.slice(-22);
  const min = Math.min(...points);
  const max = Math.max(...points);
  const path = points
    .map((point, index) => {
      const x = (index / (points.length - 1)) * 106;
      const y = 30 - ((point - min) / Math.max(max - min, 0.01)) * 24;
      return `${index === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  const positive = points.at(-1)! >= points[0];
  return (
    <svg className="sparkline" viewBox="0 0 108 32" aria-label={`${analysis.symbol} recent price trend`}>
      <path d={path} fill="none" stroke={positive ? "#14b8a6" : "#f97316"} strokeWidth="2.25" strokeLinecap="round" />
    </svg>
  );
}

function PriceChart({ analysis, period }: { analysis: Analysis; period: Period }) {
  const prices = analysis.prices.slice(-PERIOD_POINTS[period]);
  const anchors = [...prices, analysis.support, analysis.resistance];
  const min = Math.min(...anchors) * 0.992;
  const max = Math.max(...anchors) * 1.008;
  const y = (value: number) => 244 - ((value - min) / (max - min)) * 214;
  const line = prices.map((value, index) => `${index ? "L" : "M"}${(index / (prices.length - 1)) * 760},${y(value)}`).join(" ");
  const area = `${line} L760,250 L0,250 Z`;
  return (
    <div className="chart-wrap">
      <svg className="price-chart" viewBox="0 0 820 276" role="img" aria-label={`${analysis.symbol} ${period} price chart`}>
        <defs>
          <linearGradient id="area" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#2dd4bf" stopOpacity="0.28" />
            <stop offset="100%" stopColor="#2dd4bf" stopOpacity="0" />
          </linearGradient>
        </defs>
        {[0, 1, 2, 3, 4].map((tick) => {
          const value = min + ((max - min) * tick) / 4;
          const py = y(value);
          return <g key={tick}><line x1="0" x2="760" y1={py} y2={py} className="gridline" /><text x="772" y={py + 4} className="axis-label">${value.toFixed(0)}</text></g>;
        })}
        <line x1="0" x2="760" y1={y(analysis.support)} y2={y(analysis.support)} className="support-line" />
        <text x="8" y={y(analysis.support) - 7} className="support-label">SUPPORT ${analysis.support.toFixed(0)}</text>
        <line x1="0" x2="760" y1={y(analysis.resistance)} y2={y(analysis.resistance)} className="resistance-line" />
        <path d={area} fill="url(#area)" />
        <path d={line} fill="none" stroke="#2dd4bf" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
        <circle cx="760" cy={y(prices.at(-1)!)} r="5" fill="#0f172a" stroke="#5eead4" strokeWidth="3" />
      </svg>
    </div>
  );
}

function ScoreRing({ score }: { score: number }) {
  const radius = 48;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference * (1 - score / 100);
  return (
    <div className="score-ring" aria-label={`Put sell score ${score} out of 100`}>
      <svg viewBox="0 0 120 120"><circle className="ring-track" cx="60" cy="60" r={radius} /><circle className="ring-value" cx="60" cy="60" r={radius} strokeDasharray={circumference} strokeDashoffset={offset} /></svg>
      <div><strong>{score}</strong><span>/100</span></div>
    </div>
  );
}

function SignalBars({ analysis }: { analysis: Analysis }) {
  return <div className="signal-list">{analysis.components.map((component) => (
    <div className="signal" key={component.label} title={component.explanation}>
      <div className="signal-row"><span>{component.label}</span><strong>{component.score}<small>/{component.max}</small></strong></div>
      <div className="bar"><i style={{ width: `${(component.score / component.max) * 100}%` }} /></div>
    </div>
  ))}</div>;
}

export default function Home() {
  const [symbol, setSymbol] = useState("AAPL");
  const [period, setPeriod] = useState<Period>("3M");
  const [liveData, setLiveData] = useState<Record<string, LiveMarketSymbol>>({});
  const [feedState, setFeedState] = useState<"loading" | "live" | "demo" | "error">("loading");
  const [feedMessage, setFeedMessage] = useState("Connecting to market provider…");
  const [feedSource, setFeedSource] = useState<"massive" | "yfinance" | null>(null);
  const [liveAnalyses, setLiveAnalyses] = useState<Record<string, LiveAnalysisPayload>>({});
  const [optionState, setOptionState] = useState<"loading" | "live" | "demo" | "error">("loading");
  const [optionMessage, setOptionMessage] = useState("Loading provider-backed option chain…");
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    fetch(`/api/market?symbols=${ANALYSES.map((item) => item.symbol).join(",")}`, { signal: controller.signal, cache: "no-store" })
      .then(async (response) => {
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || "Unable to load market data");
        const records = Object.fromEntries((payload.data as LiveMarketSymbol[]).map((item) => [item.symbol, item]));
        setLiveData(records);
        setFeedState("live");
        const source = payload.source === "massive" ? "massive" : "yfinance";
        setFeedSource(source);
        setFeedMessage(source === "massive" ? "Massive authenticated market feed" : payload.provider_fallback?.length ? "Yahoo Finance connected after Massive entitlement fallback" : "Yahoo Finance near-real-time market feed");
      })
      .catch((error: Error) => {
        if (error.name === "AbortError") return;
        setFeedState(error.message.includes("unavailable") ? "demo" : "error");
        setFeedMessage(error.message);
      });
    return () => controller.abort();
  }, [refreshKey]);

  useEffect(() => {
    const controller = new AbortController();
    fetch(`/api/analyze/${symbol}`, { signal: controller.signal, cache: "no-store" })
      .then(async (response) => {
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || "Unable to load option analysis");
        setLiveAnalyses((current) => ({ ...current, [symbol]: payload as LiveAnalysisPayload }));
        setOptionState("live");
        setOptionMessage("Provider-backed score and option chain loaded");
      })
      .catch((error: Error) => {
        if (error.name === "AbortError") return;
        setOptionState(error.message.includes("unavailable") ? "demo" : "error");
        setOptionMessage(error.message);
      });
    return () => controller.abort();
  }, [symbol, refreshKey]);

  const analyses = useMemo(() => ANALYSES.map((item) => liveData[item.symbol] ? hydrateWithLiveMarket(item, liveData[item.symbol]) : item), [liveData]);
  const marketAnalysis = useMemo(() => analyses.find((item) => item.symbol === symbol)!, [analyses, symbol]);
  const analysis = useMemo(() => liveAnalyses[symbol] ? hydrateWithLiveAnalysis(marketAnalysis, liveAnalyses[symbol]) : marketAnalysis, [liveAnalyses, marketAnalysis, symbol]);
  const selectedTimestamp = liveAnalyses[symbol]?.market.timestamp || liveData[symbol]?.timestamp;
  const updated = selectedTimestamp ? `Quote ${new Date(selectedTimestamp).toLocaleString()}` : "Deterministic fallback data";

  return (
    <main>
      <header className="topbar">
        <a className="brand" href="#"><span className="brand-mark">SX</span><span>Stock<span className="accent">X</span><small>Options intelligence</small></span></a>
        <div className="top-actions"><a className="nav-link" href="/scanner">Daily scanners</a><span className={`demo-pill feed-${feedState}`}><i /> {feedState === "live" ? `${feedSource === "massive" ? "Massive" : "Yahoo"} connected` : feedState === "loading" ? "Connecting" : "Demo fallback"}</span><button className="refresh" onClick={() => { setFeedState("loading"); setOptionState("loading"); setFeedMessage("Connecting to market provider…"); setOptionMessage("Loading provider-backed option chain…"); setRefreshKey((value) => value + 1); }} disabled={feedState === "loading" || optionState === "loading"} aria-label="Refresh market analysis">↻ Refresh analysis</button><div className="avatar">MT</div></div>
      </header>

      <div className="app-shell">
        <aside>
          <div className="aside-heading"><div><span>WATCHLIST</span><small>{analyses.length} symbols</small></div><button aria-label="Add symbol">+</button></div>
          <div className="watchlist">
            {analyses.map((item) => <button className={`watch-item ${item.symbol === symbol ? "active" : ""}`} key={item.symbol} onClick={() => { setOptionState(liveAnalyses[item.symbol] ? "live" : "loading"); setOptionMessage(liveAnalyses[item.symbol] ? "Provider-backed score and option chain loaded" : "Loading provider-backed option chain…"); setSymbol(item.symbol); }}>
              <div className="ticker"><span>{item.symbol}</span><small>{item.name}</small></div><Sparkline analysis={item} /><div className="quote"><strong>${item.price.toFixed(2)}</strong><span className={item.change >= 0 ? "up" : "down"}>{item.change >= 0 ? "+" : ""}{item.change.toFixed(2)}%</span></div>
            </button>)}
          </div>
          <div className="method-card"><span className="method-icon">◇</span><div><strong>Rules, not predictions</strong><p>Every point is linked to an explicit signal. No black-box AI scoring.</p></div></div>
          <p className="disclaimer">Decision support only. Not financial advice.</p>
        </aside>

        <section className="workspace">
          <div className="workspace-head">
            <div><div className="eyebrow">PUT SELL ANALYSIS <span>•</span> {updated}</div><div className="stock-title"><div className="stock-logo">{analysis.symbol.slice(0, 1)}</div><div><h1>{analysis.symbol}</h1><p>{analysis.name}</p></div><div className="live-price"><strong>${analysis.price.toFixed(2)}</strong><span className={analysis.change >= 0 ? "up" : "down"}>{analysis.change >= 0 ? "▲" : "▼"} {Math.abs(analysis.change).toFixed(2)}%</span></div></div></div>
            <div className="score-summary"><ScoreRing score={analysis.score} /><div><span>SETUP QUALITY</span><strong>{analysis.rating}</strong><small>Cash-secured put</small></div></div>
          </div>

          <div className="metric-strip">
            <div><span>Trend</span><strong className="positive-dot">{analysis.trend}</strong></div><div><span>RSI (14)</span><strong>{analysis.rsi.toFixed(1)}</strong><small>Neutral</small></div><div><span>IV rank</span><strong>{analysis.ivRank == null ? "N/A" : `${analysis.ivRank.toFixed(0)}%`}</strong><small>{analysis.ivRank == null ? `${analysis.ivHistorySamples}/20 IV observations` : `${analysis.ivHistorySamples} observations`}</small></div><div><span>Expected move</span><strong>±${analysis.expectedMove.toFixed(2)}</strong><small>31-day model</small></div><div><span>Key support</span><strong>${analysis.support.toFixed(2)}</strong><small>{((analysis.price - analysis.support) / analysis.price * 100).toFixed(1)}% below spot</small></div>
          </div>

          <div className={`data-notice ${feedState}`}><span>{feedState === "live" ? feedSource === "massive" ? "MASSIVE" : "YAHOO" : "DATA"}</span><div><strong>{feedMessage}</strong><p>{feedState === "live" ? feedSource === "massive" ? "Prices and daily charts use Massive REST data. Data timing follows your Massive plan entitlement." : "Prices and daily charts use yfinance data. Yahoo data may be delayed and is not an exchange-certified real-time feed." : "The dashboard is showing deterministic fixtures. Configure MASSIVE_API_KEY for the preferred feed, or start the local Python API for Yahoo fallback."}</p></div></div>

          <div className={`data-notice ${optionState}`}><span>{optionState === "live" ? "OPTIONS" : "CHAIN"}</span><div><strong>{optionMessage}</strong><p>{optionState === "live" ? `The score, signals, expected move, warnings, and ranked put contracts are hydrated from ${liveAnalyses[symbol]?.source === "massive" ? "Massive" : "Yahoo Finance"}. IV rank uses the locally persisted Massive-derived history when at least 20 observations are available.` : "Until the analysis API responds, contract rows remain deterministic placeholders and are visibly labeled as demo data."}</p></div></div>

          {analysis.warnings.length > 0 && <div className="warning-banner"><span>!</span><div><strong>Risk filter requires attention</strong><p>{analysis.warnings.join(" ")}</p></div></div>}

          <div className="main-grid">
            <article className="panel chart-panel">
              <div className="panel-head"><div><span>PRICE STRUCTURE</span><h2>Trend & technical levels</h2></div><div className="periods">{(Object.keys(PERIOD_POINTS) as Period[]).map((item) => <button className={period === item ? "active" : ""} onClick={() => setPeriod(item)} key={item}>{item}</button>)}</div></div>
              <PriceChart analysis={analysis} period={period} />
              <div className="chart-legend"><span><i className="price-key" /> Price</span><span><i className="support-key" /> Support</span><span><i className="resistance-key" /> Resistance</span></div>
            </article>
            <article className="panel signals-panel"><div className="panel-head"><div><span>SCORE COMPOSITION</span><h2>10 deterministic signals</h2></div><button className="text-button">Methodology ↗</button></div><SignalBars analysis={analysis} /></article>
          </div>

          <article className="panel candidates-panel">
            <div className="panel-head"><div><span>RANKED CONTRACTS</span><h2>Top put-selling candidates</h2></div><div className="liquidity-note"><i /> {optionState === "live" ? "Provider-backed contracts · liquidity filters applied" : "Demo contracts · analysis API pending"}</div></div>
            <div className="table-wrap"><table><thead><tr><th>Rank</th><th>Expiration</th><th>Strike</th><th>Premium</th><th>Break-even</th><th>Delta</th><th>Est. POP<span title="Estimated as 1 - absolute delta">?</span></th><th>Open interest</th><th>Contract score</th><th></th></tr></thead><tbody>{analysis.candidates.map((candidate, index) => <tr key={`${candidate.expiration}-${candidate.strike}`}><td><span className={`rank rank-${index + 1}`}>{index + 1}</span></td><td><strong>{candidate.expiration}</strong><small>{candidate.dte} DTE</small></td><td><strong>${candidate.strike.toFixed(0)}</strong>{candidate.strike < analysis.support && <small className="safe">Below support</small>}</td><td><strong>${candidate.premium.toFixed(2)}</strong><small>{candidate.returnOnCash.toFixed(2)}% ROC</small></td><td>${candidate.breakeven.toFixed(2)}</td><td>{candidate.delta.toFixed(2)}</td><td><strong>{candidate.pop}%</strong></td><td>{candidate.oi.toLocaleString()}</td><td><strong className="contract-score">{candidate.score}</strong><small>/100</small></td><td><button className="inspect">Inspect →</button></td></tr>)}</tbody></table></div>
          </article>
        </section>
      </div>
    </main>
  );
}
