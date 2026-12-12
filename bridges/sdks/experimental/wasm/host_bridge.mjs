/**
 * bridges/sdks/wasm/host_bridge.mjs — In-Process WebAssembly WASI Bridge (stdio default + http switch).
 * Instantiates compiled `build/symon_core.wasm` (Go WASI Reactor via //go:wasmexport) in shared
 * linear memory and dispatches encoded frames cleanly over `stdio` pipes OR `http` router boundary.
 */
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import readline from "node:readline";
import { fileURLToPath } from "node:url";
import { WASI } from "node:wasi";

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const STACK_ROOT = path.resolve(HERE, "../../../..");
const WASM_BIN = path.join(HERE, "build", "symon_core.wasm");
const API_STDIO_SCRIPT = path.join(STACK_ROOT, "engine", "api", "stdio_server.py");

function resolvePython() {
  const vp = path.join(STACK_ROOT, ".venv", "bin", "python");
  return existsSync(vp) ? vp : "python3";
}

export class SymonWasmClient {
  constructor(opts = {}) {
    this.mode = opts.transport || "stdio";
    this.apiBaseUrl = (opts.apiBaseUrl || "http://127.0.0.1:8000").replace(/\/+$/, "");
    this.bearerToken = opts.bearerToken;
    this.wasmInstance = null;
    this.apiProc = null;
    this.apiPending = new Map();
  }

  get transport() {
    return this.mode;
  }

  setTransport(mode) {
    if (mode !== "stdio" && mode !== "http") throw new Error(`Bad transport: ${mode}`);
    this.mode = mode;
    return this.mode;
  }

  async _ensureWasm() {
    if (this.wasmInstance) return this.wasmInstance;
    const wasmBytes = readFileSync(WASM_BIN);
    const wasi = new WASI({ version: "preview1", args: ["symon_core.wasm"], env: {} });
    const module = await WebAssembly.compile(wasmBytes);
    const instance = await WebAssembly.instantiate(module, wasi.getImportObject());
    wasi.initialize(instance);
    this.wasmInstance = instance;
    return instance;
  }

  async wasmCodec(cmdObj) {
    const inst = await this._ensureWasm();
    const { memory, symon_alloc, symon_dispatch, symon_out_ptr } = inst.exports;
    const inBytes = Buffer.from(JSON.stringify(cmdObj), "utf8");
    const inPtr = symon_alloc(inBytes.length);
    new Uint8Array(memory.buffer, inPtr, inBytes.length).set(inBytes);
    const outLen = symon_dispatch(inPtr, inBytes.length);
    const outPtr = symon_out_ptr();
    const outStr = Buffer.from(memory.buffer, outPtr, outLen).toString("utf8");
    return JSON.parse(outStr);
  }

  async _ensureApiStdio() {
    if (this.apiProc && this.apiProc.exitCode === null) return;
    await new Promise((resolve, reject) => {
      const proc = spawn(resolvePython(), ["-u", API_STDIO_SCRIPT], {
        cwd: path.join(STACK_ROOT, "engine", "api"),
        env: { ...process.env, PYTHONUNBUFFERED: "1", SYMON_LOCAL_TRANSPORT: "stdio" },
        stdio: ["pipe", "pipe", "pipe"],
      });
      this.apiProc = proc;
      let ready = false;
      const rl = readline.createInterface({ input: proc.stdout });
      rl.on("line", (ln) => {
        const clean = ln.trim();
        if (!clean) return;
        let msg;
        try {
          msg = JSON.parse(clean);
        } catch {
          return;
        }
        if (msg.event === "ready" && !ready) {
          ready = true;
          resolve();
          return;
        }
        const waiter = this.apiPending.get(String(msg.id || ""));
        if (waiter) waiter(msg);
      });
      proc.on("exit", (c) => {
        if (!ready) reject(new Error(`API stdio exited (${c})`));
      });
    });
  }

  async requestJson(method, reqPath, payload = null) {
    const id = randomBytes(6).toString("hex");
    const [p, qs = ""] = reqPath.split("?", 2);
    const hdrs = [["Accept", "application/json"]];
    if (payload !== null) hdrs.push(["Content-Type", "application/json"]);
    if (this.bearerToken) hdrs.push(["Authorization", `Bearer ${this.bearerToken}`]);

    const encoded = await this.wasmCodec({
      op: "encode_asgi",
      id,
      method,
      path: p,
      query_string: qs,
      headers: hdrs,
      payload,
    });

    if (this.mode === "stdio") {
      await this._ensureApiStdio();
      return new Promise((resolve) => {
        let status = 500;
        const chunks = [];
        this.apiPending.set(id, (ev) => {
          if (ev.event === "start") status = Number(ev.status || 500);
          else if (ev.event === "chunk" && ev.data_b64) chunks.push(Buffer.from(ev.data_b64, "base64"));
          else if (ev.event === "end") {
            this.apiPending.delete(id);
            resolve({
              status,
              body: JSON.parse(Buffer.concat(chunks).toString("utf8")),
              wasm_framed: Boolean(encoded?.ok),
            });
          }
        });
        this.apiProc.stdin.write(JSON.stringify(encoded.envelope) + "\n");
      });
    }

    const resp = await fetch(`${this.apiBaseUrl}${reqPath}`, {
      method: method.toUpperCase(),
      headers: Object.fromEntries(hdrs),
      body: payload !== null ? JSON.stringify(payload) : undefined,
    });
    return { status: resp.status, body: await resp.json(), wasm_framed: Boolean(encoded?.ok) };
  }

  close() {
    try {
      this.apiProc?.kill();
    } catch {}
  }
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const args = process.argv.slice(2);
  let transport = "stdio";
  let reqPath = "/health";
  let host = "http://127.0.0.1:8000";
  let bench = 0;
  for (let i = 0; i < args.length; i++) {
    if (args[i] === "--transport" && args[i + 1]) transport = args[++i];
    else if (args[i] === "--path" && args[i + 1]) reqPath = args[++i];
    else if (args[i] === "--host" && args[i + 1]) host = args[++i];
    else if (args[i] === "--bench" && args[i + 1]) bench = Number(args[++i]) || 20;
  }
  const client = new SymonWasmClient({
    transport,
    apiBaseUrl: host,
    bearerToken: process.env.SYMON_ADMIN_TOKEN,
  });
  try {
    if (bench > 0) {
      await client.requestJson("GET", reqPath);
      const samples = [];
      let status = 0;
      for (let i = 0; i < bench; i++) {
        const t0 = performance.now();
        const r = await client.requestJson("GET", reqPath);
        status = r.status;
        samples.push(performance.now() - t0);
      }
      samples.sort((a, b) => a - b);
      const mean = samples.reduce((s, x) => s + x, 0) / samples.length;
      const p50 = samples[Math.floor(samples.length / 2)];
      const p95 = samples[Math.min(samples.length - 1, Math.floor(samples.length * 0.95))];
      console.log(
        JSON.stringify({
          runtime: "wasm",
          transport: client.transport,
          path: reqPath,
          status,
          iters: bench,
          mean_ms: Number(mean.toFixed(3)),
          p50_ms: Number(p50.toFixed(3)),
          p95_ms: Number(p95.toFixed(3)),
        })
      );
    } else {
      const t0 = performance.now();
      const res = await client.requestJson("GET", reqPath);
      console.log(
        JSON.stringify({
          runtime: "wasm",
          transport: client.transport,
          status: res.status,
          elapsed_ms: Number((performance.now() - t0).toFixed(3)),
          wasm_framed: res.wasm_framed,
          body: res.body,
        })
      );
    }
  } finally {
    client.close();
  }
}
