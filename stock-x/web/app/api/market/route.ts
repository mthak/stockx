const SUPPORTED = new Set(["AAPL", "QQQ", "NVDA", "MSFT", "SPY"]);

export async function GET(request: Request) {
  const requestUrl = new URL(request.url);
  const requested = (requestUrl.searchParams.get("symbols") || "AAPL,QQQ,NVDA,MSFT,SPY")
    .split(",").map((symbol) => symbol.trim().toUpperCase()).filter((symbol) => SUPPORTED.has(symbol));
  const symbols = [...new Set(requested)];
  if (!symbols.length) return Response.json({ error: "No supported symbols requested" }, { status: 400 });

  const apiBaseUrl = (process.env.MARKET_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
  const upstream = new URL(`${apiBaseUrl}/api/market`);
  upstream.searchParams.set("symbols", symbols.join(","));
  try {
    const response = await fetch(upstream, { cache: "no-store", signal: AbortSignal.timeout(30_000) });
    const payload = await response.json();
    if (!response.ok) {
      const detail = payload.detail || payload.error || `Yahoo market API returned HTTP ${response.status}`;
      return Response.json({ error: detail, code: "MARKET_API_ERROR" }, { status: 502 });
    }
    return Response.json(payload, { headers: { "Cache-Control": "private, no-store" } });
  } catch (error) {
    const detail = error instanceof Error ? error.message : "Unable to reach the local market API";
    return Response.json({ error: `Local market API unavailable: ${detail}`, code: "MARKET_API_UNAVAILABLE" }, { status: 503 });
  }
}
