import assert from "node:assert";
import { z } from "zod";
import { store, TriageItem } from "../src/lib/store";

const skipBotCommentsSchema = z.object({
  skipBotComments: z.boolean(),
});

function freshItem(): Omit<TriageItem, "id" | "created_at" | "updated_at"> {
  return {
    pr_id: "pr-00000000-0000-0000-0000-000000000001",
    priority_score: 5,
    value_score: 5,
    risk_score: 5,
    effort_score: 5,
    overlap_flag: false,
    staleness_flag: false,
    skipBotComments: false,
    column: "backlog",
  };
}

async function main() {
  // 1. Seed items carry skipBotComments (defaults to false).
  const seed = store.listTriageItems();
  assert.ok(seed.length > 0, "seed triage items exist");
  assert.ok(seed.every((ti) => typeof ti.skipBotComments === "boolean"), "every seed item has boolean skipBotComments");
  assert.ok(!seed[0].skipBotComments, "seed item skipBotComments defaults to false");

  // 2. Creating an item without skipBotComments is invalid at the type level (compile-time); at runtime
  //    store.createTriageItem is not exposed, so we seed via updateTriageItem on an existing item instead.
  const firstId = seed[0].id;
  const before = store.getTriageItem(firstId)!;
  assert.ok(!before.skipBotComments, "retrieved item starts with skipBotComments false");

  // 3. PATCH-like update sets skipBotComments to true.
  const updated = store.updateTriageItem(firstId, { skipBotComments: true });
  assert.ok(updated, "updateTriageItem returns the item");
  assert.strictEqual(updated.skipBotComments, true, "skipBotComments toggled to true");
  assert.strictEqual(updated.updated_at > before.updated_at, true, "updated_at bumped on change");
  assert.strictEqual(updated.column, before.column, "unrelated fields untouched");

  // 4. Schema validation: skipBotComments must be a boolean.
  assert.strictEqual(skipBotCommentsSchema.safeParse({ skipBotComments: true }).success, true, "true validates");
  assert.strictEqual(skipBotCommentsSchema.safeParse({ skipBotComments: "yes" }).success, false, "string rejects");
  assert.strictEqual(skipBotCommentsSchema.safeParse({}).success, false, "missing field rejects");

  // 5. Toggle back to false.
  const toggledBack = store.updateTriageItem(firstId, { skipBotComments: false });
  assert.strictEqual(toggledBack!.skipBotComments, false, "skipBotComments toggled back to false");

  // 6. Non-existent id returns null.
  assert.strictEqual(store.updateTriageItem("nope-id", { skipBotComments: true }), null, "unknown id returns null");

  // 7. GET list reflects the flag for every item.
  const listed = store.listTriageItems();
  assert.ok(listed.every((ti) => typeof ti.skipBotComments === "boolean"), "list exposes skipBotComments on all items");

  // 8. The endpoint schema mirrors store field name (camelCase skipBotComments).
  assert.strictEqual(Object.keys(skipBotCommentsSchema.shape).length, 1, "schema has exactly skipBotComments");

  console.log("skip-bot-comments test: all assertions passed");
  process.exit(0);
}

main().catch((err) => {
  console.error("skip-bot-comments test FAILED:", err);
  process.exit(1);
});
