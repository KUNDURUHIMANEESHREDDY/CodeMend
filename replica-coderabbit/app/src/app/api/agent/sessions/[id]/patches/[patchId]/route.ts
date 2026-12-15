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

const patchSchema = z.object({
  status: z.enum(["pending", "applied", "rejected"]),
});

export async function PATCH(
  request: Request,
  { params }: { params: Promise<{ id: string; patchId: string }> }
) {
  try {
    const { id, patchId } = await params;
    const body = await request.json();
    const parsed = patchSchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json({ ok: false, error: parsed.error.flatten() }, { status: 400 });
    }
    const res = await proxyRequest(`/agent/sessions/${id}/patches/${patchId}`, { method: "PUT", body: parsed.data });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to update patch" }, { status: 500 });
  }
}
