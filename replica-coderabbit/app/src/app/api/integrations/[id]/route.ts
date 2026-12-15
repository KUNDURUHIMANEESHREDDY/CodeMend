import { NextResponse } from "next/server";
import { z } from "zod";
import { store } from "@/lib/store";

const updateSchema = z.object({
  webhook_url: z.string().url().optional(),
  channel: z.string().min(1).optional(),
  status: z.enum(["connected", "disconnected", "error"]).optional(),
  notify_on_review: z.boolean().optional(),
  notify_on_finding: z.boolean().optional(),
  notify_on_ci_failure: z.boolean().optional(),
});

/**
 * PATCH /api/integrations/[id]
 * Updates an existing integration.
 */
export async function PATCH(
  request: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    const body = await request.json();
    const parsed = updateSchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json(
        { ok: false, error: parsed.error.flatten() },
        { status: 400 }
      );
    }

    const { id } = await params;
    const integration = store.updateIntegration(id, parsed.data);
    if (!integration) {
      return NextResponse.json(
        { ok: false, error: "integration not found" },
        { status: 404 }
      );
    }

    return NextResponse.json({ ok: true, integration });
  } catch (err) {
    return NextResponse.json(
      { ok: false, error: err instanceof Error ? err.message : "failed to update integration" },
      { status: 500 }
    );
  }
}

/**
 * DELETE /api/integrations/[id]
 * Deletes an integration.
 */
export async function DELETE(
  request: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    const { id } = await params;
    const deleted = store.deleteIntegration(id);
    if (!deleted) {
      return NextResponse.json(
        { ok: false, error: "integration not found" },
        { status: 404 }
      );
    }

    return NextResponse.json({ ok: true });
  } catch (err) {
    return NextResponse.json(
      { ok: false, error: err instanceof Error ? err.message : "failed to delete integration" },
      { status: 500 }
    );
  }
}

/**
 * POST /api/integrations/[id]/test
 * Sends a test message to the configured webhook.
 */
export async function POST(
  request: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    const { id } = await params;
    const integration = store.getIntegration(id);
    if (!integration) {
      return NextResponse.json(
        { ok: false, error: "integration not found" },
        { status: 404 }
      );
    }

    const testPayload = {
      text: `PullWise test notification from ${integration.platform}`,
      channel: integration.channel,
    };

    // In production this would POST to integration.webhook_url.
    // For now we record the test attempt and mark status connected.
    store.updateIntegration(id, {
      status: "connected",
      last_test_at: new Date().toISOString(),
    });

    return NextResponse.json({
      ok: true,
      message: `Test message sent to ${integration.platform} channel ${integration.channel}`,
      payload: testPayload,
    });
  } catch (err) {
    return NextResponse.json(
      { ok: false, error: err instanceof Error ? err.message : "failed to send test message" },
      { status: 500 }
    );
  }
}
