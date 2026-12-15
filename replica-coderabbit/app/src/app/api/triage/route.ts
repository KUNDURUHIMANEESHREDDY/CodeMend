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

const listTriageSchema = z.object({
  column: z.string().optional(),
  repo_id: z.string().uuid().optional(),
});

export async function GET(request: Request) {
  try {
    const { searchParams } = new URL(request.url);
    const parsed = listTriageSchema.safeParse({ column: searchParams.get("column"), repo_id: searchParams.get("repo_id") });
    if (!parsed.success) {
      return NextResponse.json({ ok: false, error: parsed.error.flatten() }, { status: 400 });
    }
    const qs = new URLSearchParams();
    if (parsed.data.column) qs.set("column", parsed.data.column);
    if (parsed.data.repo_id) qs.set("repo_id", parsed.data.repo_id);
    const res = await proxyRequest(`/triage${qs.toString() ? `?${qs.toString()}` : ""}`);
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to list triage" }, { status: 500 });
  }
}

const createTriageSchema = z.object({
  pr_id: z.string().uuid(),
  priority_score: z.number().optional(),
  value_score: z.number().optional(),
  risk_score: z.number().optional(),
  effort_score: z.number().optional(),
  overlap_flag: z.boolean().optional(),
  staleness_flag: z.boolean().optional(),
  skip_bot_comments: z.boolean().optional(),
  suggested_reviewer_id: z.string().uuid().optional(),
  column: z.string().optional(),
});

export async function POST(request: Request) {
  try {
    const body = await request.json();
    const parsed = createTriageSchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json({ ok: false, error: parsed.error.flatten() }, { status: 400 });
    }
    const res = await proxyRequest("/triage", { method: "POST", body: parsed.data });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to create triage item" }, { status: 500 });
  }
}
