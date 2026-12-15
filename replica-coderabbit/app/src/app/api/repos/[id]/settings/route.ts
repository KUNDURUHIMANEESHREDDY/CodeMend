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

const upsertConfigSchema = z.object({
  yaml_content: z.string().min(1),
  profile: z.enum(["quiet", "chill", "assertive"]).optional(),
  auto_review_rules: z.record(z.string(), z.any()).optional(),
  path_instructions: z.array(z.any()).optional(),
});

/**
 * GET /api/repos/:id/settings
 * Get the configuration for a repository (or its org default).
 * Query: ?org_id=...
 */
export async function GET(request: Request, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    const { searchParams } = new URL(request.url);
    const qs = searchParams.get("org_id") ? `?org_id=${searchParams.get("org_id")}` : "";
    const res = await proxyRequest(`/repos/${id}/settings${qs}`);
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to get config" }, { status: 500 });
  }
}

/**
 * POST /api/repos/:id/settings
 * Update the repository settings.
 */
export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    const body = await request.json();
    const parsed = upsertConfigSchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json({ ok: false, error: parsed.error.flatten() }, { status: 400 });
    }

    const res = await proxyRequest(`/repos/${id}/settings`, { method: "POST", body: parsed.data });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to save config" }, { status: 500 });
  }
}
