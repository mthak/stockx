export type ComponentScore = { label: string; score: number; max: number; explanation: string };
export type Candidate = { expiration: string; dte: number; strike: number; premium: number; breakeven: number; delta: number; pop: number; oi: number; score: number; returnOnCash: number };
export type Analysis = {
  symbol: string; name: string; price: number; change: number; score: number; rating: string; trend: string;
  rsi: number; ivRank: number | null; ivHistorySamples: number; expectedMove: number; support: number; resistance: number; warnings: string[];
  prices: number[]; components: ComponentScore[]; candidates: Candidate[];
};
export type LiveMarketSymbol = {
  symbol: string; name: string; price: number; change: number; timestamp: string;
  history: { date: string; open: number; high: number; low: number; close: number; volume: number }[];
};
export type LiveAnalysisPayload = {
  source: "massive" | "yfinance";
  symbol: string;
  market: { last_price: number; timestamp: string; history: { timestamp: string; close: number }[] };
  technicals: { rsi: number; support: number; resistance: number };
  options: { iv_rank: number | null; iv_history_samples: number; expected_move: number };
  strategy_score: {
    total_score: number; rating: string;
    components: { name: string; score: number; max_score: number; direction: string; explanation: string }[];
    warnings: { message: string }[];
  };
  recommendations: {
    expiration: string; strike: number; premium: number; breakeven: number; delta: number;
    estimated_probability_of_profit: number; open_interest: number; score: number;
  }[];
};

const component = (label: string, score: number, max: number, explanation: string): ComponentScore => ({ label, score, max, explanation });
const makePrices = (spot: number, seed: number) => Array.from({ length: 72 }, (_, index) => {
  const progress = index / 71;
  const baseline = spot * (0.9 + progress * 0.1);
  const wave = Math.sin((index + seed) / 5.4) * spot * 0.018 + Math.cos((index + seed) / 11) * spot * 0.009;
  return Number((baseline + wave).toFixed(2));
}).map((price, index, values) => index === values.length - 1 ? spot : price);
const candidates = (spot: number, support: number, baseScore: number): Candidate[] => [
  { expiration: "Sep 18, 2026", dte: 35, strike: Math.floor((support - 2) / 5) * 5, premium: +(spot * 0.009).toFixed(2), delta: -0.18, pop: 82, oi: 2384, score: Math.min(96, baseScore + 5), returnOnCash: 1.42 },
  { expiration: "Sep 11, 2026", dte: 28, strike: Math.floor((support - 7) / 5) * 5, premium: +(spot * 0.0065).toFixed(2), delta: -0.13, pop: 87, oi: 1906, score: Math.min(94, baseScore + 2), returnOnCash: 1.12 },
  { expiration: "Sep 25, 2026", dte: 42, strike: Math.floor((support + 3) / 5) * 5, premium: +(spot * 0.012).toFixed(2), delta: -0.24, pop: 76, oi: 2741, score: Math.max(60, baseScore - 2), returnOnCash: 1.77 },
].map((item) => ({ ...item, breakeven: +(item.strike - item.premium).toFixed(2) }));

const build = (symbol: string, name: string, price: number, change: number, score: number, rating: string, rsi: number, ivRank: number, expectedMove: number, support: number, resistance: number, seed: number, warnings: string[] = []): Analysis => ({
  symbol, name, price, change, score, rating, rsi, ivRank, ivHistorySamples: 52, expectedMove, support, resistance, warnings, trend: score >= 70 ? "Bullish" : "Neutral", prices: makePrices(price, seed),
  components: [
    component("Trend / EMA", Math.min(15, Math.round(score * .16)), 15, "20/50/200 EMA structure"),
    component("RSI", rsi >= 38 && rsi <= 62 ? 10 : 6, 10, "Neutral momentum is preferred"),
    component("Support", Math.min(20, Math.round(score * .22)), 20, "Distance from modeled support"),
    component("IV rank", Math.round(ivRank / 100 * 15), 15, "Relative option-premium richness"),
    component("ATR / move", Math.min(10, Math.round(score * .11)), 10, "Realized and implied move containment"),
    component("Bollinger", Math.min(5, Math.round(score * .055)), 5, "Position within volatility bands"),
    component("Relative volume", Math.min(5, Math.round(score * .05)), 5, "Participation confirmation"),
    component("Put open interest", Math.min(10, Math.round(score * .105)), 10, "Liquidity and positioning near strikes"),
    component("MACD", Math.min(5, Math.round(score * .05)), 5, "Momentum direction"),
    component("Options flow", Math.min(5, Math.round(score * .045)), 5, "Demo positioning proxy; live flow pending"),
  ], candidates: candidates(price, support, score),
});

export const ANALYSES: Analysis[] = [
  build("AAPL", "Apple Inc.", 226.40, 1.18, 86, "EXCELLENT", 54.2, 68, 11.82, 218.10, 231.80, 4),
  build("QQQ", "Invesco QQQ Trust", 584.70, 0.42, 79, "GOOD", 58.8, 61, 26.94, 566.20, 591.40, 9),
  build("NVDA", "NVIDIA Corporation", 181.20, 2.34, 88, "EXCELLENT", 61.4, 79, 15.28, 171.50, 187.20, 14),
  build("MSFT", "Microsoft Corporation", 523.80, -0.31, 73, "ACCEPTABLE", 47.1, 55, 25.96, 507.40, 535.10, 19),
  build("SPY", "SPDR S&P 500 ETF", 643.20, 0.18, 76, "GOOD", 56.7, 48, 27.15, 625.80, 649.30, 25),
];

function liveRsi(prices: number[], period = 14) {
  const changes = prices.slice(1).map((price, index) => price - prices[index]).slice(-period);
  const gain = changes.reduce((sum, change) => sum + Math.max(change, 0), 0) / period;
  const loss = changes.reduce((sum, change) => sum + Math.abs(Math.min(change, 0)), 0) / period;
  return loss === 0 ? 100 : 100 - 100 / (1 + gain / loss);
}

export function hydrateWithLiveMarket(analysis: Analysis, live: LiveMarketSymbol): Analysis {
  const recent = live.history.slice(-72);
  const levelWindow = live.history.slice(-20);
  const prices = recent.map((day) => day.close);
  if (prices.length) prices[prices.length - 1] = live.price;
  return {
    ...analysis,
    name: live.name || analysis.name,
    price: live.price,
    change: live.change,
    prices,
    rsi: Number(liveRsi(live.history.map((day) => day.close)).toFixed(1)),
    support: Math.min(...levelWindow.map((day) => day.low)),
    resistance: Math.max(...levelWindow.map((day) => day.high)),
  };
}

const SIGNAL_LABELS: Record<string, string> = {
  trend: "Trend / EMA", rsi: "RSI", support: "Support", iv_rank: "IV rank",
  atr_expected_move: "ATR / move", bollinger: "Bollinger", relative_volume: "Relative volume",
  put_open_interest: "Put open interest", macd: "MACD", options_flow: "Options flow",
};

export function hydrateWithLiveAnalysis(analysis: Analysis, live: LiveAnalysisPayload): Analysis {
  const referenceDate = new Date(live.market.timestamp);
  const components = live.strategy_score.components.map((item) => ({
    label: SIGNAL_LABELS[item.name] || item.name,
    score: Number(item.score.toFixed(1)), max: item.max_score, explanation: item.explanation,
  }));
  const trend = live.strategy_score.components.find((item) => item.name === "trend")?.direction || analysis.trend;
  const prices = live.market.history.slice(-72).map((bar) => bar.close);
  if (prices.length) prices[prices.length - 1] = live.market.last_price;
  const candidates = live.recommendations.map((item) => {
    const expirationDate = new Date(`${item.expiration}T00:00:00`);
    return {
      expiration: expirationDate.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" }),
      dte: Math.max(0, Math.round((expirationDate.getTime() - referenceDate.getTime()) / 86_400_000)),
      strike: item.strike, premium: item.premium, breakeven: item.breakeven, delta: item.delta,
      pop: item.estimated_probability_of_profit, oi: item.open_interest, score: item.score,
      returnOnCash: Number(((item.premium / item.strike) * 100).toFixed(2)),
    };
  });
  return {
    ...analysis,
    price: live.market.last_price,
    score: Math.round(live.strategy_score.total_score), rating: live.strategy_score.rating,
    trend: trend.charAt(0).toUpperCase() + trend.slice(1), rsi: live.technicals.rsi,
    ivRank: live.options.iv_rank, ivHistorySamples: live.options.iv_history_samples || 0, expectedMove: live.options.expected_move,
    support: live.technicals.support, resistance: live.technicals.resistance,
    warnings: live.strategy_score.warnings.map((warning) => warning.message),
    prices: prices.length ? prices : analysis.prices, components, candidates,
  };
}
