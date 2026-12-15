import { strict as assert } from "node:assert";
import { store } from "../src/lib/store";

const ORG_ID = "org-00000000-0000-0000-0000-000000000001";
const REPO_ID = "repo-00000000-0000-0000-0000-000000000001";

let passed = 0;
function check(name: string, fn: () => void) {
  try {
    fn();
    passed++;
    console.log(`PASS: ${name}`);
  } catch (err) {
    console.error(`FAIL: ${name} — ${(err as Error).message}`);
    process.exitCode = 1;
  }
}

async function main() {
  // 1. Seed returns the two seeded post-merge actions for the org
  check("seeded post-merge actions exist for org", () => {
    const items = store.listPostMergeActions(ORG_ID);
    assert.strictEqual(items.length, 2, `expected 2 seeded actions, got ${items.length}`);
    assert.strictEqual(items[0].type, "notify_slack");
    assert.strictEqual(items[1].type, "delete_branch");
  });

  // 2. getPostMergeAction returns a seeded action by id
  check("get post-merge action by id", () => {
    const items = store.listPostMergeActions(ORG_ID);
    const first = store.getPostMergeAction(items[0].id);
    assert.ok(first, "getPostMergeAction returned null for seeded id");
    assert.strictEqual(first!.id, items[0].id);
    assert.strictEqual(first!.org_id, ORG_ID);
  });

  // 3. listPostMergeActions filters by repo_id when provided
  check("list post-merge actions filtered by repo", () => {
    const repoScoped = store.createPostMergeAction({
      org_id: ORG_ID,
      repo_id: REPO_ID,
      name: "Repo-specific delete branch",
      type: "delete_branch",
      enabled: true,
      config: {},
    });
    const all = store.listPostMergeActions(ORG_ID);
    assert.ok(all.some((a) => a.id === repoScoped.id));
    const byRepo = store.listPostMergeActions(ORG_ID, REPO_ID);
    assert.ok(byRepo.length >= 1);
    assert.ok(byRepo.every((a) => a.repo_id === REPO_ID));
  });

  // 4. createPostMergeAction assigns id and timestamps
  check("create post-merge action sets id and timestamps", () => {
    const created = store.createPostMergeAction({
      org_id: ORG_ID,
      repo_id: null,
      name: "Tag release on merge",
      type: "tag_release",
      enabled: true,
      config: { tag_pattern: "release-{{pr_number}}" },
    });
    assert.ok(created.id, "created action missing id");
    assert.strictEqual(created.org_id, ORG_ID);
    assert.ok(created.created_at, "created_at missing");
    assert.ok(created.updated_at, "updated_at missing");
    assert.strictEqual(created.type, "tag_release");
  });

  // 5. updatePostMergeAction updates fields and bumps updated_at
  check("update post-merge action name and enabled state", () => {
    const created = store.createPostMergeAction({
      org_id: ORG_ID,
      repo_id: null,
      name: "Before rename",
      type: "notify_slack",
      enabled: true,
      config: {},
    });
    const updated = store.updatePostMergeAction(created.id, {
      name: "After rename",
      enabled: false,
    });
    assert.ok(updated, "updatePostMergeAction returned null");
    assert.strictEqual(updated.name, "After rename");
    assert.strictEqual(updated.enabled, false);
    assert.ok(updated.updated_at >= created.updated_at);
  });

  // 6. updatePostMergeAction returns null for unknown id
  check("update unknown id returns null", () => {
    assert.strictEqual(
      store.updatePostMergeAction("does-not-exist", { name: "x" }),
      null
    );
  });

  // 7. deletePostMergeAction removes the action
  check("delete post-merge action removes it", () => {
    const created = store.createPostMergeAction({
      org_id: ORG_ID,
      repo_id: null,
      name: "To be deleted",
      type: "delete_branch",
      enabled: true,
      config: {},
    });
    assert.strictEqual(store.deletePostMergeAction(created.id), true);
    assert.strictEqual(store.getPostMergeAction(created.id), null);
    assert.strictEqual(
      store.listPostMergeActions(ORG_ID).some((a) => a.id === created.id),
      false
    );
  });

  // 8. deletePostMergeAction returns false for unknown id
  check("delete unknown id returns false", () => {
    assert.strictEqual(store.deletePostMergeAction("does-not-exist"), false);
  });

  console.log(`\n${passed} checks passed`);
  process.exit(0);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
