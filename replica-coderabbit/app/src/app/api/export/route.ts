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

const exportSchema = z.object({
  type: z.enum(["reviews", "findings", "ci", "integrations"]),
  org_id: z.string().uuid().optional(),
  repo_id: z.string().uuid().optional().nullable(),
});

export async function GET(request: Request) {
  try {
    const { searchParams } = new URL(request.url);
    const parsed = exportSchema.safeParse({ type: searchParams.get("type"), org_id: searchParams.get("org_id"), repo_id: searchParams.get("repo_id") ?? undefined });
    if (!parsed.success) {
      return NextResponse.json({ ok: false, error: parsed.error.flatten() }, { status: 400 });
    }
    const qs = new URLSearchParams();
    qs.set("type", parsed.data.type);
    if (parsed.data.org_id) qs.set("org_id", parsed.data.org_id);
    if (parsed.data.repo_id) qs.set("repo_id", parsed.data.repo_id);
    const res = await proxyRequest(`/export?${qs.toString()}`);
    const data = await res.text();
    const contentType = res.headers.get("content-type") ?? "text/csv";
    const disposition = res.headers.get("content-disposition") ?? `attachment; filename="export-${parsed.data.type}.csv"`;
    return new NextResponse(data, {
      status: res.status,
      headers: { "Content-Type": contentType, "Content-Disposition": disposition },
    });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to export data" }, { status: 500 });
  }
}
