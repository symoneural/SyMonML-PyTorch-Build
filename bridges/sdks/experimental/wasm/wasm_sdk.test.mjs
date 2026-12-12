import assert from "node:assert/strict";
import test from "node:test";
import { SymonWasmClient } from "./host_bridge.mjs";

test("SymonWasmClient runs compiled WASI .wasm codec over stdin/stdout and fetches profile via stdio", async () => {
  const client = new SymonWasmClient({ transport: "stdio" });
  try {
    const hashRes = await client.wasmCodec({ op: "sha256_bench", text: "SyMoNeuRaL-27B" });
    assert.equal(hashRes.ok, true);
    assert.equal(hashRes.bytes, 14);
    assert.equal(hashRes.sha256.length, 64);

    const sseRes = await client.wasmCodec({
      op: "parse_sse_delta",
      raw_line: 'data: {"choices":[{"delta":{"content":"hello wasm"}}]}',
    });
    assert.equal(sseRes.kind, "delta");
    assert.equal(sseRes.content, "hello wasm");

    assert.equal(client.setTransport("http"), "http");
    assert.equal(client.setTransport("stdio"), "stdio");

    const prof = await client.requestJson("GET", "/api/context/profile");
    assert.equal(prof.status, 200);
    assert.equal(prof.wasm_framed, true);
    assert.equal(prof.body.identity.brand, "SyMoNeuRaL");
  } finally {
    client.close();
  }
});
