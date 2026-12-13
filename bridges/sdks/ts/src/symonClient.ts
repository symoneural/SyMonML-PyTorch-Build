/**
 * bridges/sdks/ts/src/symonClient.ts — SyMoNeuRaL TypeScript SDK (stdio default + http switch).
 * Runs natively on Node v24 (--experimental-strip-types) or compiles via tsc cleanly.
 */
import { spawn } from "node:child_process";
import type { ChildProcessWithoutNullStreams } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import readline from "node:readline";
import { fileURLToPath } from "node:url";

export type LocalTransportMode = "stdio" | "http";

export interface ChatMessage {
  role: string;
  content: string | Array<Record<string, unknown>>;
}

export interface ChatOptions {
  model?: string;
  maxTokens?: number;
  temperature?: number;
  reasoningEnabled?: boolean;
  reasoningEffort?: "off" | "moderate" | "high" | "ultra";
}

export interface ApiResponse {
  status: number;
  body: unknown;
}

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const STACK_ROOT = path.resolve(HERE, "../../../..");
const TRANSPORT_FILE = path.join(STACK_ROOT, "engine", "api", "data", "local_transport.json");
const API_STDIO_SCRIPT = path.join(STACK_ROOT, "engine", "api", "stdio_server.py");
const MCP_STDIO_SCRIPT = path.join(STACK_ROOT, "bridges", "mcp-outputs", "symon-mcp", "stdio_server.py");

function resolvePython(): string {
  const envPy = (process.env.SYMON_PYTHON || "").trim();
  if (envPy && existsSync(envPy)) return envPy;
  let dir = STACK_ROOT;
  for (let i = 0; i < 6; i += 1) {
    const candidate = path.join(dir, ".venv", "bin", "python");
    if (existsSync(candidate)) return candidate;
    const parent = path.dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  const fallback = "/home/google/SymonStack/.venv/bin/python";
  return existsSync(fallback) ? fallback : "python3";
}

export function detectLocalTransport(): LocalTransportMode {
  const envVal = (process.env.SYMON_LOCAL_TRANSPORT || "").trim().toLowerCase();
  if (envVal === "stdio" || envVal === "http") return envVal;
  if (existsSync(TRANSPORT_FILE)) {
    try {
      const parsed = JSON.parse(readFileSync(TRANSPORT_FILE, "utf8"));
      const mode = String(parsed?.local_transport || "").trim().toLowerCase();
      if (mode === "stdio" || mode === "http") return mode;
    } catch {
      // Ignore corrupt transient file
    }
  }
  return "stdio";
}

interface PendingStream {
  onEvent: (ev: Record<string, unknown>) => void;
  onError: (err: Error) => void;
}

class PersistentNdjsonApiStdio {
  private proc: ChildProcessWithoutNullStreams | null = null;
  private readyPromise: Promise<void> | null = null;
  private pending = new Map<string, PendingStream>();

  private ensureStarted(): Promise<void> {
    if (this.proc && !this.proc.killed && this.proc.exitCode === null && this.readyPromise) {
      return this.readyPromise;
    }
    this.close();
    this.readyPromise = new Promise<void>((resolve, reject) => {
      const proc = spawn(resolvePython(), ["-u", API_STDIO_SCRIPT], {
        cwd: path.join(STACK_ROOT, "engine", "api"),
        env: { ...process.env, PYTHONUNBUFFERED: "1", SYMON_LOCAL_TRANSPORT: "stdio" },
        stdio: ["pipe", "pipe", "pipe"],
      });
      this.proc = proc;
      let resolved = false;
      const rl = readline.createInterface({ input: proc.stdout });
      rl.on("line", (line: string) => {
        const clean = line.trim();
        if (!clean) return;
        let msg: Record<string, unknown>;
        try {
          msg = JSON.parse(clean);
        } catch {
          return;
        }
        if (msg.event === "ready") {
          if (!resolved) {
            resolved = true;
            resolve();
          }
          return;
        }
        const rid = String(msg.id || "");
        const waiter = this.pending.get(rid);
        if (waiter) waiter.onEvent(msg);
      });
      proc.on("exit", (code) => {
        if (!resolved) reject(new Error(`engine/api stdio exited early (${code})`));
        for (const [, waiter] of this.pending) {
          waiter.onError(new Error(`engine/api stdio closed (${code})`));
        }
        this.pending.clear();
      });
    });
    return this.readyPromise;
  }

  async requestBytes(
    method: string,
    reqPath: string,
    headers: Array<[string, string]>,
    bodyObj: unknown = null,
    timeoutMs = 30000
  ): Promise<{ status: number; body: Buffer }> {
    await this.ensureStarted();
    const id = randomBytes(8).toString("hex");
    const [p, qs = ""] = reqPath.split("?", 2);
    const bodyBuf = bodyObj !== null ? Buffer.from(JSON.stringify(bodyObj), "utf8") : Buffer.alloc(0);

    return new Promise((resolve, reject) => {
      const chunks: Buffer[] = [];
      let status = 500;
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`TS stdio timeout on ${method} ${reqPath}`));
      }, timeoutMs);

      this.pending.set(id, {
        onEvent: (ev) => {
          if (ev.event === "start") {
            status = Number(ev.status || 500);
          } else if (ev.event === "chunk" && typeof ev.data_b64 === "string" && ev.data_b64) {
            chunks.push(Buffer.from(ev.data_b64, "base64"));
          } else if (ev.event === "end") {
            clearTimeout(timer);
            this.pending.delete(id);
            resolve({ status, body: Buffer.concat(chunks) });
          }
        },
        onError: (err) => {
          clearTimeout(timer);
          reject(err);
        },
      });

      this.proc!.stdin.write(
        JSON.stringify({
          id,
          method: method.toUpperCase(),
          path: p,
          raw_path: p,
          query_string: qs,
          headers,
          body_b64: bodyBuf.toString("base64"),
          client: ["127.0.0.1", 0],
        }) + "\n"
      );
    });
  }

  async *streamChat(
    headers: Array<[string, string]>,
    bodyObj: Record<string, unknown>,
    timeoutMs = 120000
  ): AsyncGenerator<string> {
    await this.ensureStarted();
    const id = randomBytes(8).toString("hex");
    const bodyBuf = Buffer.from(JSON.stringify(bodyObj), "utf8");
    const tokens: string[] = [];
    let notify: (() => void) | null = null;
    let done = false;
    let errOut: Error | null = null;
    let sseBuf = "";
    let status = 200;

    const timer = setTimeout(() => {
      errOut = new Error("TS stdio chat timeout");
      done = true;
      notify?.();
    }, timeoutMs);

    this.pending.set(id, {
      onEvent: (ev) => {
        if (ev.event === "start") {
          status = Number(ev.status || 500);
        } else if (ev.event === "chunk" && typeof ev.data_b64 === "string") {
          const text = Buffer.from(ev.data_b64, "base64").toString("utf8");
          if (status >= 400) {
            errOut = new Error(`HTTP ${status}: ${text}`);
            return;
          }
          sseBuf += text;
          let nl = sseBuf.indexOf("\n");
          while (nl !== -1) {
            const rawLine = sseBuf.slice(0, nl).trim();
            sseBuf = sseBuf.slice(nl + 1);
            if (rawLine.startsWith("data:")) {
              const pl = rawLine.slice(5).trim();
              if (pl !== "[DONE]") {
                try {
                  const obj = JSON.parse(pl);
                  const delta = obj?.choices?.[0]?.delta?.content;
                  if (typeof delta === "string" && delta) tokens.push(delta);
                } catch {
                  // ignore partial/meta
                }
              }
            }
            nl = sseBuf.indexOf("\n");
          }
          notify?.();
        } else if (ev.event === "end") {
          clearTimeout(timer);
          done = true;
          this.pending.delete(id);
          notify?.();
        }
      },
      onError: (err) => {
        clearTimeout(timer);
        errOut = err;
        done = true;
        notify?.();
      },
    });

    this.proc!.stdin.write(
      JSON.stringify({
        id,
        method: "POST",
        path: "/v1/chat/completions",
        raw_path: "/v1/chat/completions",
        query_string: "",
        headers,
        body_b64: bodyBuf.toString("base64"),
        client: ["127.0.0.1", 0],
      }) + "\n"
    );

    while (!done || tokens.length > 0) {
      if (tokens.length > 0) {
        yield tokens.shift()!;
        continue;
      }
      if (errOut) throw errOut;
      await new Promise<void>((res) => {
        notify = res;
      });
      notify = null;
    }
    if (errOut) throw errOut;
  }

  close(): void {
    if (this.proc) {
      try {
        this.proc.kill();
      } catch {
        // ignore
      }
      this.proc = null;
      this.readyPromise = null;
    }
  }
}

class PersistentMcpStdio {
  private proc: ChildProcessWithoutNullStreams | null = null;
  private readyPromise: Promise<void> | null = null;
  private pending = new Map<string, { resolve: (v: unknown) => void; reject: (e: Error) => void }>();

  private ensureStarted(): Promise<void> {
    if (this.proc && !this.proc.killed && this.proc.exitCode === null && this.readyPromise) {
      return this.readyPromise;
    }
    this.close();
    this.readyPromise = new Promise<void>((resolve, reject) => {
      const proc = spawn(resolvePython(), ["-u", MCP_STDIO_SCRIPT], {
        cwd: path.dirname(MCP_STDIO_SCRIPT),
        env: { ...process.env, PYTHONUNBUFFERED: "1", SYMON_LOCAL_TRANSPORT: "stdio" },
        stdio: ["pipe", "pipe", "pipe"],
      });
      this.proc = proc;
      const rl = readline.createInterface({ input: proc.stdout });
      rl.on("line", (ln: string) => {
        const clean = ln.trim();
        if (!clean) return;
        try {
          const msg = JSON.parse(clean);
          const waiter = this.pending.get(String(msg.id || ""));
          if (waiter) {
            this.pending.delete(String(msg.id || ""));
            waiter.resolve(msg);
          }
        } catch {
          // ignore
        }
      });
      this.rpc("initialize", {})
        .then(() => {
          proc.stdin.write(JSON.stringify({ jsonrpc: "2.0", method: "notifications/initialized", params: {} }) + "\n");
          resolve();
        })
        .catch(reject);
    });
    return this.readyPromise;
  }

  async rpc(method: string, params: Record<string, unknown> = {}): Promise<Record<string, unknown>> {
    if (!this.proc) throw new Error("MCP stdio process not started");
    const id = randomBytes(6).toString("hex");
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`MCP stdio timeout on ${method}`));
      }, 15000);
      this.pending.set(id, {
        resolve: (v) => {
          clearTimeout(timer);
          resolve(v as Record<string, unknown>);
        },
        reject: (e) => {
          clearTimeout(timer);
          reject(e);
        },
      });
      this.proc!.stdin.write(JSON.stringify({ jsonrpc: "2.0", id, method, params }) + "\n");
    });
  }

  async listTools(): Promise<unknown[]> {
    await this.ensureStarted();
    const res = await this.rpc("tools/list", {});
    return ((res.result as Record<string, unknown>)?.tools as unknown[]) || [];
  }

  close(): void {
    if (this.proc) {
      try {
        this.proc.kill();
      } catch {
        // ignore
      }
      this.proc = null;
      this.readyPromise = null;
    }
  }
}

export class SymonTypeScriptClient {
  private mode: LocalTransportMode;
  private apiBaseUrl: string;
  private mcpBaseUrl: string;
  private bearerToken: string | undefined;
  private apiStdio = new PersistentNdjsonApiStdio();
  private mcpStdio = new PersistentMcpStdio();

  constructor(opts?: {
    transport?: LocalTransportMode;
    apiBaseUrl?: string;
    mcpBaseUrl?: string;
    bearerToken?: string;
  }) {
    this.mode = opts?.transport || detectLocalTransport();
    this.apiBaseUrl = (opts?.apiBaseUrl || "http://127.0.0.1:8000").replace(/\/+$/, "");
    this.mcpBaseUrl = (opts?.mcpBaseUrl || "http://127.0.0.1:9300").replace(/\/+$/, "");
    this.bearerToken = opts?.bearerToken;
  }

  get transport(): LocalTransportMode {
    return this.mode;
  }

  setTransport(nextMode: LocalTransportMode): LocalTransportMode {
    this.mode = nextMode;
    return this.mode;
  }

  private headersList(hasBody = false): Array<[string, string]> {
    const out: Array<[string, string]> = [["Accept", "application/json"]];
    if (hasBody) out.push(["Content-Type", "application/json"]);
    if (this.bearerToken) out.push(["Authorization", `Bearer ${this.bearerToken}`]);
    return out;
  }

  async requestJson(method: string, reqPath: string, payload: unknown = null): Promise<ApiResponse> {
    if (this.mode === "stdio") {
      const res = await this.apiStdio.requestBytes(method, reqPath, this.headersList(payload !== null), payload);
      return { status: res.status, body: JSON.parse(res.body.toString("utf8")) };
    }
    const hdrs = Object.fromEntries(this.headersList(payload !== null));
    const resp = await fetch(`${this.apiBaseUrl}${reqPath}`, {
      method: method.toUpperCase(),
      headers: hdrs,
      body: payload !== null ? JSON.stringify(payload) : undefined,
    });
    const txt = await resp.text();
    return { status: resp.status, body: txt ? JSON.parse(txt) : {} };
  }

  async health(): Promise<Record<string, unknown>> {
    const r = await this.requestJson("GET", "/health");
    if (r.status !== 200) throw new Error(`TS health HTTP ${r.status}`);
    return r.body as Record<string, unknown>;
  }

  async contextProfile(): Promise<Record<string, unknown>> {
    const r = await this.requestJson("GET", "/api/context/profile");
    if (r.status !== 200) throw new Error(`TS profile HTTP ${r.status}`);
    return r.body as Record<string, unknown>;
  }

  async mcpTools(): Promise<unknown[]> {
    if (this.mode === "stdio") {
      return this.mcpStdio.listTools();
    }
    const resp = await fetch(`${this.mcpBaseUrl}/mcp/tools`);
    const doc = (await resp.json()) as { tools?: unknown[] };
    return doc.tools || [];
  }

  async *streamChat(messages: ChatMessage[], opts?: ChatOptions): AsyncGenerator<string> {
    const bodyObj = {
      model: opts?.model || "symon-27b",
      messages,
      max_tokens: opts?.maxTokens ?? 256,
      temperature: opts?.temperature ?? 0.2,
      reasoning_enabled: opts?.reasoningEnabled ?? false,
      reasoning_effort: opts?.reasoningEffort ?? "off",
      stream: true,
    };
    const hdrs = [...this.headersList(true), ["Accept", "text/event-stream"] as [string, string]];
    if (this.mode === "stdio") {
      yield* this.apiStdio.streamChat(hdrs, bodyObj);
      return;
    }
    const resp = await fetch(`${this.apiBaseUrl}/v1/chat/completions`, {
      method: "POST",
      headers: Object.fromEntries(hdrs),
      body: JSON.stringify(bodyObj),
    });
    if (!resp.ok || !resp.body) throw new Error(`TS HTTP chat failed: ${resp.status}`);
    const reader = resp.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let nl = buf.indexOf("\n");
      while (nl !== -1) {
        const line = buf.slice(0, nl).trim();
        buf = buf.slice(nl + 1);
        if (line.startsWith("data:")) {
          const pl = line.slice(5).trim();
          if (pl === "[DONE]") return;
          try {
            const obj = JSON.parse(pl);
            const delta = obj?.choices?.[0]?.delta?.content;
            if (typeof delta === "string" && delta) yield delta;
          } catch {
            // ignore
          }
        }
        nl = buf.indexOf("\n");
      }
    }
  }

  close(): void {
    this.apiStdio.close();
    this.mcpStdio.close();
  }
}
