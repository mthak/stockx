const SUPPORTED = new Set(["AAPL", "QQQ", "NVDA", "MSFT", "SPY"]);

export async function GET(_request: Request, context: { params: Promise<{ symbol: string }> }) {
  const { symbol: rawSymbol } = await context.params;
  const symbol = rawSymbol.toUpperCase();
  if (!SUPPORTED.has(symbol)) return Response.json({ error: `Unsupported symbol: ${symbol}` }, { status: 400 });

  const apiBaseUrl = (process.env.MARKET_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
  try {
    const response = await fetch(`${apiBaseUrl}/api/analyze/${symbol}`, { cache: "no-store", signal: AbortSignal.timeout(45_000) });
    const payload = await response.json();
    if (!response.ok) {
      const detail = payload.detail || payload.error || `Analysis API returned HTTP ${response.status}`;
      return Response.json({ error: detail, code: "ANALYSIS_API_ERROR" }, { status: 502 });
    }
    return Response.json(payload, { headers: { "Cache-Control": "private, no-store" } });
  } catch (error) {
    const detail = error instanceof Error ? error.message : "Unable to reach the analysis API";
    return Response.json({ error: `Analysis API unavailable: ${detail}`, code: "ANALYSIS_API_UNAVAILABLE" }, { status: 503 });
  }
}
