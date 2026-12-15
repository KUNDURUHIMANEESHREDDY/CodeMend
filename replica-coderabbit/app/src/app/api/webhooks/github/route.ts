import { NextResponse } from "next/server";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:3001/api";

async function proxyRequest(
  path: string,
  { method = "GET", body }: { method?: string; body?: unknown } = {}
): Promise<Response> {
  const url = `${API_BASE}${path}`;
  return fetch(url, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
}

export async function POST(request: Request) {
  try {
    const body = await request.text();
    const signature = request.headers.get("x-hub-signature-256") ?? "";
    const res = await proxyRequest("/webhooks/github", {
      method: "POST",
      body: JSON.parse(body || "{}"),
    });
    // Forward GitHub signature header
    const headers = new Headers(res.headers);
    // Reconstruct response
    const data = await res.json();
    return NextResponse.json(data, { status: res.status, headers });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "invalid webhook" }, { status: 400 });
  }
}
