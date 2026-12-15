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

const metricsSchema = z.object({
  org_id: z.string().uuid().optional(),
  repo_id: z.string().uuid().optional(),
});

export async function GET(request: Request) {
  try {
    const { searchParams } = new URL(request.url);
    const parsed = metricsSchema.safeParse({ org_id: searchParams.get("org_id"), repo_id: searchParams.get("repo_id") });
    if (!parsed.success) {
      return NextResponse.json({ ok: false, error: parsed.error.flatten() }, { status: 400 });
    }
    const qs = new URLSearchParams();
    if (parsed.data.org_id) qs.set("org_id", parsed.data.org_id);
    if (parsed.data.repo_id) qs.set("repo_id", parsed.data.repo_id);
    const res = await proxyRequest(`/dashboard/metrics${qs.toString() ? `?${qs.toString()}` : ""}`);
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to get metrics" }, { status: 500 });
  }
}
