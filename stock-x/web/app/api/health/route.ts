export async function GET() {
  return Response.json(
    { status: "ok", service: "stock-x-dashboard" },
    { headers: { "Cache-Control": "no-store" } },
  );
}
