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

const listPrsSchema = z.object({
  repo_id: z.string().uuid().optional(),
  status: z.string().optional(),
});

export async function GET(request: Request) {
  try {
    const { searchParams } = new URL(request.url);
    const parsed = listPrsSchema.safeParse({ repo_id: searchParams.get("repo_id"), status: searchParams.get("status") });
    if (!parsed.success) {
      return NextResponse.json({ ok: false, error: parsed.error.flatten() }, { status: 400 });
    }
    const qs = new URLSearchParams();
    if (parsed.data.repo_id) qs.set("repo_id", parsed.data.repo_id);
    if (parsed.data.status) qs.set("status", parsed.data.status);
    const res = await proxyRequest(`/prs${qs.toString() ? `?${qs.toString()}` : ""}`);
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to list PRs" }, { status: 500 });
  }
}

const createPrSchema = z.object({
  repo_id: z.string().uuid(),
  platform_pr_number: z.number(),
  title: z.string().min(1),
  description: z.string().optional(),
  author_login: z.string().min(1),
  author_avatar_url: z.string().optional(),
  base_branch: z.string().min(1),
  head_branch: z.string().min(1),
  head_sha: z.string().min(1),
});

export async function POST(request: Request) {
  try {
    const body = await request.json();
    const parsed = createPrSchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json({ ok: false, error: parsed.error.flatten() }, { status: 400 });
    }
    const res = await proxyRequest("/prs", { method: "POST", body: parsed.data });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to create PR" }, { status: 500 });
  }
}
