const STRATEGIES = new Set(["put_sell", "long_call", "covered_call"]);
const UNIVERSES = new Set(["combined", "sp500", "nasdaq100"]);
const HORIZONS = new Set(["standard", "weekly", "biweekly", "monthly", "long_term"]);

export async function GET(request: Request, context: { params: Promise<{ strategy: string }> }) {
  const { strategy } = await context.params;
  if (!STRATEGIES.has(strategy)) return Response.json({ error: `Unsupported scanner strategy: ${strategy}` }, { status: 400 });
  const requestUrl = new URL(request.url);
  const universe = requestUrl.searchParams.get("universe") || "combined";
  const limit = requestUrl.searchParams.get("limit") || "20";
  const horizon = requestUrl.searchParams.get("horizon") || "standard";
  if (!UNIVERSES.has(universe)) return Response.json({ error: `Unsupported universe: ${universe}` }, { status: 400 });
  if (!HORIZONS.has(horizon)) return Response.json({ error: `Unsupported horizon: ${horizon}` }, { status: 400 });

  const apiBaseUrl = (process.env.MARKET_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
  const upstream = new URL(`${apiBaseUrl}/api/scanner/${strategy}`);
  upstream.searchParams.set("universe", universe);
  upstream.searchParams.set("limit", limit);
  upstream.searchParams.set("horizon", horizon);
  try {
    const response = await fetch(upstream, { cache: "no-store", signal: AbortSignal.timeout(15_000) });
    const payload = await response.json();
    if (!response.ok) {
      const detail = payload.detail || payload.error || `Scanner API returned HTTP ${response.status}`;
      return Response.json({ error: detail, code: response.status === 404 ? "SCAN_NOT_READY" : "SCANNER_API_ERROR" }, { status: response.status });
    }
    return Response.json(payload, { headers: { "Cache-Control": "private, no-store" } });
  } catch (error) {
    const detail = error instanceof Error ? error.message : "Unable to reach the scanner API";
    return Response.json({ error: `Scanner API unavailable: ${detail}`, code: "SCANNER_API_UNAVAILABLE" }, { status: 503 });
  }
}
