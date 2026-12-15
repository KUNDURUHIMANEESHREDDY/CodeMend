import { NextResponse } from "next/server";
import { z } from "zod";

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

const createSessionSchema = z.object({
  pr_id: z.string().uuid(),
});

export async function GET(request: Request) {
  try {
    const { searchParams } = new URL(request.url);
    const pr_id = searchParams.get("pr_id") ?? undefined;
    const qs = pr_id ? `?pr_id=${pr_id}` : "";
    const res = await proxyRequest(`/agent/sessions${qs}`);
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to list agent sessions" }, { status: 500 });
  }
}

export async function POST(request: Request) {
  try {
    const body = await request.json();
    const parsed = createSessionSchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json({ ok: false, error: parsed.error.flatten() }, { status: 400 });
    }
    const res = await proxyRequest("/agent/sessions", { method: "POST", body: parsed.data });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to create agent session" }, { status: 500 });
  }
}
