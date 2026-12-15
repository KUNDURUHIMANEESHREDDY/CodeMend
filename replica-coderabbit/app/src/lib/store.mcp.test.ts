import assert from "node:assert/strict";
import { store, type MCPServer } from "./store";

const ORG_ID = "org-00000000-0000-0000-0000-000000000001";

let passed = 0;
let failed = 0;

function check(name: string, fn: () => void) {
  try {
    fn();
    passed += 1;
    console.log(`PASS: ${name}`);
  } catch (err) {
    failed += 1;
    console.error(`FAIL: ${name} — ${(err as Error).message}`);
  }
}

// Seed data: 2 MCP servers.
check("listMCPServers returns the 2 seeded servers", () => {
  const all = store.listMCPServers();
  assert.strictEqual(all.length, 2, `expected 2, got ${all.length}`);
  assert.strictEqual(all[0].name, "GitHub MCP");
  assert.strictEqual(all[1].name, "Filesystem MCP");
});

check("listMCPServers filters by org_id", () => {
  const acme = store.listMCPServers(ORG_ID);
  assert.strictEqual(acme.length, 2);
  const none = store.listMCPServers("org-unknown");
  assert.strictEqual(none.length, 0);
});

check("getMCPServer returns a seeded server by id", () => {
  const gh = store.getMCPServer("mcp-00000000-0000-0000-0000-000000000001");
  assert.ok(gh);
  assert.strictEqual(gh!.org_id, ORG_ID);
  assert.strictEqual(gh!.transport, "stdio");
  assert.strictEqual(gh!.is_enabled, true);
  assert.strictEqual(gh!.status, "connected");
});

check("getMCPServer returns null for unknown id", () => {
  assert.strictEqual(store.getMCPServer("mcp-unknown"), null);
});

check("createMCPServer adds a server and returns it", () => {
  const before = store.listMCPServers().length;
  const created = store.createMCPServer({
    org_id: ORG_ID,
    name: "Test MCP",
    transport: "http",
    url: "https://mcp.test.example.com/sse",
    is_enabled: true,
    status: "disconnected",
  });
  assert.ok(created.id);
  assert.strictEqual(created.name, "Test MCP");
  assert.strictEqual(created.transport, "http");
  assert.strictEqual(created.url, "https://mcp.test.example.com/sse");
  assert.strictEqual(created.is_enabled, true);
  assert.strictEqual(created.status, "disconnected");
  assert.ok(created.created_at);
  assert.ok(created.updated_at);
  assert.strictEqual(store.listMCPServers().length, before + 1);
});

check("getMCPServer returns the newly created server", () => {
  const created = store.createMCPServer({
    org_id: ORG_ID,
    name: "Lookup MCP",
    transport: "sse",
    is_enabled: false,
    status: "error",
  });
  const found = store.getMCPServer(created.id);
  assert.ok(found);
  assert.strictEqual(found!.name, "Lookup MCP");
  assert.strictEqual(found!.status, "error");
});

check("updateMCPServer updates name and status", () => {
  const created = store.createMCPServer({
    org_id: ORG_ID,
    name: "To Update",
    transport: "stdio",
    is_enabled: true,
    status: "disconnected",
  });
  const updated = store.updateMCPServer(created.id, {
    name: "Updated MCP",
    status: "connected",
  });
  assert.ok(updated);
  assert.strictEqual(updated!.name, "Updated MCP");
  assert.strictEqual(updated!.status, "connected");
  assert.strictEqual(updated!.transport, "stdio"); // unchanged
});

check("updateMCPServer returns null for unknown id", () => {
  assert.strictEqual(store.updateMCPServer("mcp-unknown", { name: "x" }), null);
});

check("toggleMCPServer flips is_enabled", () => {
  const created = store.createMCPServer({
    org_id: ORG_ID,
    name: "To Toggle",
    transport: "stdio",
    is_enabled: true,
    status: "disconnected",
  });
  const first = store.toggleMCPServer(created.id);
  assert.ok(first);
  assert.strictEqual(first!.is_enabled, false);
  const second = store.toggleMCPServer(created.id);
  assert.ok(second);
  assert.strictEqual(second!.is_enabled, true);
});

check("toggleMCPServer returns null for unknown id", () => {
  assert.strictEqual(store.toggleMCPServer("mcp-unknown"), null);
});

check("deleteMCPServer removes a server", () => {
  const before = store.listMCPServers().length;
  const created = store.createMCPServer({
    org_id: ORG_ID,
    name: "To Delete",
    transport: "stdio",
    is_enabled: true,
    status: "disconnected",
  });
  assert.strictEqual(store.listMCPServers().length, before + 1);
  assert.strictEqual(store.deleteMCPServer(created.id), true);
  assert.strictEqual(store.getMCPServer(created.id), null);
  assert.strictEqual(store.listMCPServers().length, before);
});

check("deleteMCPServer returns false for unknown id", () => {
  assert.strictEqual(store.deleteMCPServer("mcp-unknown"), false);
});

check("seed servers have required fields", () => {
  const gh = store.getMCPServer("mcp-00000000-0000-0000-0000-000000000001")!;
  const fs = store.getMCPServer("mcp-00000000-0000-0000-0000-000000000002")!;
  assert.strictEqual(gh.env?.["GITHUB_TOKEN"], "ghp_example");
  assert.strictEqual(fs.env, null);
  assert.strictEqual(gh.args?.[0], "-y");
  assert.strictEqual(fs.is_enabled, false);
  assert.strictEqual(fs.last_connected_at, null);
});

console.log(`\n${passed} passed, ${failed} failed out of ${passed + failed}`);
process.exit(failed === 0 ? 0 : 1);
