import assert from "node:assert";
import { Store, StackStatus } from "@/lib/store";

const store = new Store();

// 1. Seeded stacks exist
let stacks = store.listStacks();
assert.strictEqual(stacks.length, 2, "seeded stack count is 2");

// 2. getStack returns a seeded stack by id
const stack1 = store.getStack(stacks[0].id);
assert.ok(stack1, "getStack returns seeded stack");
assert.strictEqual(stack1?.title, "OAuth + dark mode stack");
assert.strictEqual(stack1?.status, "open");
assert.strictEqual(stack1?.base_branch, "main");

// 3. listStacks can filter by repo_id
const stacksForRepo = store.listStacks(stack1!.repo_id);
assert.ok(stacksForRepo.length >= 1, "listStacks(repoId) returns stacks for that repo");

// 4. createStack adds a new stack and returns it with generated id/timestamps
const created = store.createStack({
  repo_id: stack1!.repo_id,
  title: "Test stack",
  base_branch: "develop",
  status: "open",
});
assert.ok(created.id, "createStack generates an id");
assert.strictEqual(created.title, "Test stack");
assert.strictEqual(created.status, "open");
assert.ok(created.created_at && created.updated_at, "createStack sets timestamps");

// 5. listStacks now includes the created stack
stacks = store.listStacks();
assert.strictEqual(stacks.length, 3, "stack count after create is 3");

// 6. updateStack modifies fields
const updated = store.updateStack(created.id, {
  title: "Renamed stack",
  status: "closed" as StackStatus,
});
assert.ok(updated, "updateStack returns the updated stack");
assert.strictEqual(updated!.title, "Renamed stack");
assert.strictEqual(updated!.status, "closed");
assert.match(updated!.updated_at, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/, "updated_at is an ISO timestamp");

// 7. addStackPR adds a PR to a stack
const sp = store.addStackPR(created.id, "pr-test-001", 1);
assert.ok(sp, "addStackPR returns the created StackPR");
assert.strictEqual(sp!.stack_id, created.id);
assert.strictEqual(sp!.pr_id, "pr-test-001");
assert.strictEqual(sp!.position, 1);

// 8. addStackPR prevents duplicate PR in same stack
const dup = store.addStackPR(created.id, "pr-test-001", 2);
assert.strictEqual(dup, null, "addStackPR returns null for duplicate PR");

// 9. listStackPRs returns PRs for the stack
const stackPRs = store.listStackPRs(created.id);
assert.strictEqual(stackPRs.length, 1, "listStackPRs returns 1 stack PR");

// 10. getStackPR returns the StackPR by id
const gotSp = store.getStackPR(sp!.id);
assert.ok(gotSp, "getStackPR returns the stack PR");
assert.strictEqual(gotSp!.pr_id, "pr-test-001");

// 11. removeStackPR removes the PR from the stack
const removed = store.removeStackPR(created.id, "pr-test-001");
assert.strictEqual(removed, true, "removeStackPR returns true");
assert.strictEqual(store.listStackPRs(created.id).length, 0, "stack PR list is empty after removal");

// 12. deleteStack removes the stack and cascades to its stack PRs
store.addStackPR(created.id, "pr-test-002", 1);
const deleted = store.deleteStack(created.id);
assert.strictEqual(deleted, true, "deleteStack returns true");
assert.strictEqual(store.getStack(created.id), null, "getStack returns null after delete");
assert.strictEqual(store.listStackPRs(created.id).length, 0, "cascade removes stack PRs");
assert.strictEqual(store.listStacks().length, 2, "stack count back to 2 after delete");

console.log("All 12 stack CRUD assertions passed.");
