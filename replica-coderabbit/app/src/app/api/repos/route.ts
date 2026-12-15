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

const listReposSchema = z.object({
  org_id: z.string().uuid().optional(),
});

/**
 * GET /api/repos
 * List connected repositories.
 * Query: ?org_id=...
 * Returns: { repos: Repository[] }
 */
export async function GET(request: Request) {
  try {
    const { searchParams } = new URL(request.url);
    const parsed = listReposSchema.safeParse({ org_id: searchParams.get("org_id") ?? undefined });
    if (!parsed.success) {
      return NextResponse.json({ ok: false, error: parsed.error.flatten() }, { status: 400 });
    }

    const qs = parsed.data.org_id ? `?org_id=${parsed.data.org_id}` : "";
    const res = await proxyRequest(`/repos${qs}`);
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to list repos" }, { status: 500 });
  }
}

const createRepoSchema = z.object({
  org_id: z.string().uuid(),
  installation_id: z.string().min(1),
  repo_owner: z.string().min(1),
  repo_name: z.string().min(1),
  platform: z.string().default("github"),
  auto_review: z.boolean().default(true),
  review_profile: z.enum(["quiet", "chill", "assertive"]).default("chill"),
  config_source: z.string().default("web"),
});

/**
 * POST /api/repos
 * Connect a new repository.
 */
export async function POST(request: Request) {
  try {
    const body = await request.json();
    const parsed = createRepoSchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json({ ok: false, error: parsed.error.flatten() }, { status: 400 });
    }

    const res = await proxyRequest("/repos", { method: "POST", body: parsed.data });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to connect repo" }, { status: 500 });
  }
}
