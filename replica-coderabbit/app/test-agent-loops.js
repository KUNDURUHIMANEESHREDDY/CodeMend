/**
 * AI Agent Loops - End-to-End Test
 * 
 * Simulates a complete agentic review loop:
 *   1. Create agent session for a PR
 *   2. Advance through review → propose → apply → re-verify steps
 *   3. Approve/reject patches at each step
 *   4. Verify final session state
 * 
 * Run: node test-agent-loops.js
 */

import { store } from "./src/lib/store.ts";

let passed = 0;
let failed = 0;

function assert(condition, message) {
  if (condition) {
    passed++;
    console.log(`  ✅ ${message}`);
  } else {
    failed++;
    console.log(`  ❌ ${message}`);
    process.exitCode = 1;
  }
}

async function main() {
  console.log("🧪 AI Agent Loops - End-to-End Test\n");

  // ── 1. List existing sessions (seed data) ──
  console.log("1️⃣  Seed data check:");
  const seedSessions = store.listAgentSessions();
  assert(seedSessions.length >= 1, "at least one seed agent session exists");

  const seedSession = seedSessions[0];
  assert(seedSession.status === "running", "seed session is running");
  assert(seedSession.total_steps === 4, "seed session has 4 total steps");
  assert(seedSession.current_step === 1, "seed session starts at step 1");

  const seedSteps = store.listAgentSteps(seedSession.id);
  assert(seedSteps.length === 4, "seed session has 4 steps");
  assert(seedSteps[0].step_type === "review", "step 1 is review");
  assert(seedSteps[0].status === "completed", "review step is completed");
  assert(seedSteps[1].step_type === "propose", "step 2 is propose");
  assert(seedSteps[2].step_type === "apply", "step 3 is apply");
  assert(seedSteps[2].status === "pending", "apply step is pending (awaiting patches)");

  const seedPatches = store.listAgentPatches(seedSteps[2].id);
  assert(seedPatches.length === 2, "seed session has 2 pending patches");
  assert(seedPatches.every((p) => p.status === "pending"), "all patches are pending");

  // ── 2. Create a new agent session ──
  console.log("\n2️⃣  Create new agent session:");
  const pr = store.getPullRequest(seedSession.pr_id);
  assert(pr !== null, "PR exists for seed session");

  const newSession = store.createAgentSession({
    pr_id: pr.id,
    status: "running",
    current_step: 1,
    total_steps: 4,
    findings_resolved: 0,
    findings_total: 3,
    patches_applied: 0,
    patches_rejected: 0,
  });
  assert(newSession.id !== undefined, "new session created with id");
  assert(newSession.status === "running", "new session status is running");
  assert(newSession.findings_total === 3, "new session tracks 3 findings");

  // ── 3. Create steps and patches for new session ──
  console.log("\n3️⃣  Create agent steps and patches:");
  const reviewStep = store.createAgentStep({
    session_id: newSession.id,
    step_type: "review",
    input_summary: `PR #${pr.platform_pr_number}: ${pr.title}`,
    output_summary: "Found 3 findings: 1 high, 1 medium, 1 low",
    status: "completed",
  });
  assert(reviewStep.step_type === "review", "review step created");
  assert(reviewStep.status === "completed", "review step marked completed");

  const proposeStep = store.createAgentStep({
    session_id: newSession.id,
    step_type: "propose",
    input_summary: "3 open findings from review step",
    output_summary: "Proposed 3 patches for all findings",
    status: "completed",
  });
  assert(proposeStep.step_type === "propose", "propose step created");

  const applyStep = store.createAgentStep({
    session_id: newSession.id,
    step_type: "apply",
    input_summary: "3 proposed patches awaiting approval",
    output_summary: null,
    status: "pending",
  });
  assert(applyStep.step_type === "apply", "apply step created");

  const verifyStep = store.createAgentStep({
    session_id: newSession.id,
    step_type: "re-verify",
    input_summary: null,
    output_summary: null,
    status: "pending",
  });
  assert(verifyStep.step_type === "re-verify", "re-verify step created");

  const patch1 = store.createAgentPatch({
    session_id: newSession.id,
    step_id: applyStep.id,
    file_path: "src/auth/oauth.ts",
    original_code: "return redirect(returnUrl);",
    proposed_code: "const allowed = new URL(returnUrl).origin; if (!ALLOWED_ORIGINS.includes(allowed)) return redirect(\"/\"); return redirect(returnUrl);",
    status: "pending",
  });
  assert(patch1.status === "pending", "patch 1 created as pending");

  const patch2 = store.createAgentPatch({
    session_id: newSession.id,
    step_id: applyStep.id,
    file_path: "src/components/Nav.tsx",
    original_code: "<ul>{links}</ul>",
    proposed_code: "<ul>{links.map(l => <Link key={l.id} href={l.url}>{l.text}</Link>)}</ul>",
    status: "pending",
  });
  assert(patch2.status === "pending", "patch 2 created as pending");

  // ── 4. Simulate patch approval/rejection ──
  console.log("\n4️⃣  Simulate patch approvals:");
  const updatedPatch1 = store.updateAgentPatch(patch1.id, { status: "applied" });
  assert(updatedPatch1.status === "applied", "patch 1 marked applied");

  const updatedPatch2 = store.updateAgentPatch(patch2.id, { status: "rejected" });
  assert(updatedPatch2.status === "rejected", "patch 2 marked rejected");

  // ── 5. Update session counters ──
  console.log("\n5️⃣  Update session counters:");
  store.updateAgentSession(newSession.id, {
    patches_applied: 1,
    patches_rejected: 1,
    current_step: 3,
  });
  const updatedSession = store.getAgentSession(newSession.id);
  assert(updatedSession.patches_applied === 1, "session patches_applied = 1");
  assert(updatedSession.patches_rejected === 1, "session patches_rejected = 1");
  assert(updatedSession.current_step === 3, "session current_step = 3");

  // ── 6. Complete the session ──
  console.log("\n6️⃣  Complete agent session:");
  const finalStep = store.createAgentStep({
    session_id: newSession.id,
    step_type: "re-verify",
    input_summary: "All patches processed, re-verifying PR",
    output_summary: "1 patch applied, 1 rejected. 2 of 3 findings resolved.",
    status: "completed",
  });
  assert(finalStep.status === "completed", "final re-verify step completed");

  store.updateAgentSession(newSession.id, {
    status: "completed",
    current_step: 4,
    findings_resolved: 2,
  });
  const completedSession = store.getAgentSession(newSession.id);
  assert(completedSession.status === "completed", "session marked completed");
  assert(completedSession.findings_resolved === 2, "2 findings resolved");
  assert(completedSession.current_step === 4, "all 4 steps complete");

  // ── 7. Verify session retrieval ──
  console.log("\n7️⃣  Verify session retrieval with steps and patches:");
  const allSteps = store.listAgentSteps(newSession.id);
  console.log(`     DEBUG: found ${allSteps.length} steps for session ${newSession.id}`);
  allSteps.forEach((s, i) => console.log(`     step ${i}: ${s.step_type} (${s.status})`));
  assert(allSteps.length >= 4, "new session has at least 4 steps");
  const appliedPatches = store.listAgentPatches(applyStep.id).filter((p) => p.status === "applied");
  const rejectedPatches = store.listAgentPatches(applyStep.id).filter((p) => p.status === "rejected");
  assert(appliedPatches.length === 1, "1 applied patch on apply step");
  assert(rejectedPatches.length === 1, "1 rejected patch on apply step");

  // ── 8. Delete session ──
  console.log("\n8️⃣  Delete session cleanup:");
  const deleted = store.deleteAgentSession(newSession.id);
  assert(deleted === true, "session deleted successfully");
  const gone = store.getAgentSession(newSession.id);
  assert(gone === null, "deleted session not retrievable");

  // ── Summary ──
  console.log(`\n📊 Results: ${passed} passed, ${failed} failed`);
  if (failed === 0) {
    console.log("✅ All AI agent loop tests passed!");
  } else {
    console.log("❌ Some tests failed.");
    process.exitCode = 1;
  }
}

main().catch((err) => {
  console.error("Test failed with error:", err);
  process.exitCode = 1;
});
