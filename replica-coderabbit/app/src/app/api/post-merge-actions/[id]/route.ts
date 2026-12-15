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

const postMergeActionPatchSchema = z.object({
  name: z.string().min(1).optional(),
  type: z.enum(["notify_slack", "delete_branch", "tag_release"]).optional(),
  enabled: z.boolean().optional(),
  config: z.record(z.string(), z.unknown()).optional(),
});

export async function GET(request: Request, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    const res = await proxyRequest(`/post-merge-actions/${id}`);
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to get post-merge action" }, { status: 500 });
  }
}

export async function PATCH(request: Request, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    const body = await request.json();
    const patch = postMergeActionPatchSchema.safeParse(body);
    if (!patch.success) {
      return NextResponse.json({ ok: false, error: patch.error.flatten() }, { status: 400 });
    }
    const res = await proxyRequest(`/post-merge-actions/${id}`, { method: "PUT", body: patch.data });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to update post-merge action" }, { status: 500 });
  }
}

export async function DELETE(request: Request, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    const res = await proxyRequest(`/post-merge-actions/${id}`, { method: "DELETE" });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ ok: false, error: err instanceof Error ? err.message : "failed to delete post-merge action" }, { status: 500 });
  }
}
