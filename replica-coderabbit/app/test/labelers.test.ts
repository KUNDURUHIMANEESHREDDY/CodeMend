import assert from "node:assert";
import { Store } from "@/lib/store";

const store = new Store();

// 1. Seeded labelers exist (2)
const labelers = store.listLabelers("org-00000000-0000-0000-0000-000000000001");
assert.strictEqual(labelers.length, 2, "seeded labeler count is 2");

// 2. getLabeler returns a seeded labeler by id
const first = store.getLabeler(labelers[0].id);
assert.ok(first, "getLabeler returns seeded labeler");
assert.strictEqual(first?.name, "frontend");
assert.strictEqual(first?.color, "#3b82f6");
assert.strictEqual(first?.auto_apply, true);
assert.strictEqual(first?.enabled, true);
assert.strictEqual(first?.rules.length, 2);

// 3. listLabelers filters by repo_id
const repoScoped = store.listLabelers("org-00000000-0000-0000-0000-000000000001", "repo-00000000-0000-0000-0000-000000000001");
assert.ok(repoScoped.length >= 1, "listLabelers(repoId) returns repo-scoped labelers");

// 4. createLabeler adds a new labeler with generated id/timestamps
const created = store.createLabeler({
  org_id: "org-00000000-0000-0000-0000-000000000001",
  repo_id: null,
  name: "Test labeler",
  color: "#ef4444",
  auto_apply: false,
  enabled: true,
  rules: [{ pattern: "docs/**", match_on: "path", action: "add" }],
});
assert.ok(created.id, "createLabeler generates an id");
assert.strictEqual(created.name, "Test labeler");
assert.strictEqual(created.color, "#ef4444");
assert.strictEqual(created.auto_apply, false);
assert.strictEqual(created.enabled, true);
assert.ok(created.created_at && created.updated_at, "createLabeler sets timestamps");

// 5. listLabelers now includes the created labeler
const all = store.listLabelers("org-00000000-0000-0000-0000-000000000001");
assert.strictEqual(all.length, 3, "labeler count after create is 3");

// 6. updateLabeler modifies fields
const updated = store.updateLabeler(created.id, {
  name: "Renamed labeler",
  enabled: false,
});
assert.ok(updated, "updateLabeler returns the updated labeler");
assert.strictEqual(updated!.name, "Renamed labeler");
assert.strictEqual(updated!.enabled, false);

// 7. getLabeler after update reflects changes
const afterUpdate = store.getLabeler(created.id);
assert.strictEqual(afterUpdate?.name, "Renamed labeler");
assert.strictEqual(afterUpdate?.enabled, false);

// 8. deleteLabeler removes the labeler
const deleted = store.deleteLabeler(created.id);
assert.strictEqual(deleted, true, "deleteLabeler returns true");
assert.strictEqual(store.getLabeler(created.id), null, "getLabeler returns null after delete");
assert.strictEqual(store.listLabelers("org-00000000-0000-0000-0000-000000000001").length, 2, "labeler count back to 2 after delete");

console.log("All 8 labeler CRUD assertions passed.");
