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
  org_id: z.string().uuid().optional(),
});

export async function GET(request: Request) {
  try {
    const { searchParams } = new URL(request.url);
    const parsed = querySchema.safeParse({ org_id: searchParams.get("org_id") });
    if (!parsed.success) {
      return NextResponse.json({ ok: false, error: parsed.error.flatten() }, { status: 400 });
    }
    const qs = parsed.data.org_id ? `?org_id=${parsed.data.org_id}` : "";
    const res = await proxyRequest(`/mcp-servers${qs}`);
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to list mcp servers" }, { status: 500 });
  }
}

const createMCPServerSchema = z.object({
  org_id: z.string().uuid(),
  name: z.string().min(1).max(100),
  description: z.string().nullable().optional(),
  transport: z.enum(["stdio", "sse", "http"]),
  command: z.string().nullable().optional(),
  args: z.array(z.string()).nullable().optional(),
  url: z.string().nullable().optional(),
  env: z.record(z.string(), z.string()).nullable().optional(),
  is_enabled: z.boolean().optional(),
  status: z.enum(["connected", "disconnected", "error"]).optional(),
});

export async function POST(request: Request) {
  try {
    const body = await request.json();
    const parsed = createMCPServerSchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json({ ok: false, error: parsed.error.flatten() }, { status: 400 });
    }
    const res = await proxyRequest("/mcp-servers", { method: "POST", body: parsed.data });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to create mcp server" }, { status: 500 });
  }
}
