import assert from "node:assert/strict";
import test from "node:test";
import { SymonTypeScriptClient } from "../src/symonClient.ts";

test("SymonTypeScriptClient switches stdio/http cleanly and queries profile + MCP over stdio", async () => {
  const client = new SymonTypeScriptClient({ transport: "stdio" });
  try {
    assert.equal(client.transport, "stdio");
    assert.equal(client.setTransport("http"), "http");
    assert.equal(client.setTransport("stdio"), "stdio");

    const prof = await client.contextProfile();
    assert.equal(prof.ok, true);
    assert.equal((prof.identity as Record<string, unknown>).brand, "SyMoNeuRaL");

    const tools = await client.mcpTools();
    assert.ok(tools.length >= 12);
  } finally {
    client.close();
  }
});
