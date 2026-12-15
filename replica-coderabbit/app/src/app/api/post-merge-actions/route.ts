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

const querySchema = z.object({
  org_id: z.string().uuid(),
  repo_id: z.string().uuid().optional().nullable(),
});

export async function GET(request: Request) {
  try {
    const { searchParams } = new URL(request.url);
    const parsed = querySchema.safeParse({ org_id: searchParams.get("org_id"), repo_id: searchParams.get("repo_id") ?? undefined });
    if (!parsed.success) {
      return NextResponse.json({ ok: false, error: parsed.error.flatten() }, { status: 400 });
    }
    const qs = new URLSearchParams();
    qs.set("org_id", parsed.data.org_id);
    if (parsed.data.repo_id) qs.set("repo_id", parsed.data.repo_id);
    const res = await proxyRequest(`/post-merge-actions?${qs.toString()}`);
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to list post-merge actions" }, { status: 500 });
  }
}

const postMergeActionSchema = z.object({
  org_id: z.string().uuid(),
  repo_id: z.string().uuid().optional().nullable(),
  name: z.string().min(1),
  type: z.enum(["notify_slack", "delete_branch", "tag_release"]),
  enabled: z.boolean().optional(),
  config: z.record(z.string(), z.unknown()).optional(),
});

export async function POST(request: Request) {
  try {
    const body = await request.json();
    const parsed = postMergeActionSchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json({ ok: false, error: parsed.error.flatten() }, { status: 400 });
    }
    const res = await proxyRequest("/post-merge-actions", { method: "POST", body: parsed.data });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to create post-merge action" }, { status: 500 });
  }
}
