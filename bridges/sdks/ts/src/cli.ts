import { detectLocalTransport, SymonTypeScriptClient } from "./symonClient.ts";
import type { LocalTransportMode } from "./symonClient.ts";

function parseArgs(argv: string[]) {
  const out: { transport: LocalTransportMode; path: string; host: string; bench: number } = {
    transport: detectLocalTransport(),
    path: "/health",
    host: "http://127.0.0.1:8000",
    bench: 0,
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--transport" && argv[i + 1]) out.transport = argv[++i] as LocalTransportMode;
    else if (a === "--path" && argv[i + 1]) out.path = argv[++i];
    else if (a === "--host" && argv[i + 1]) out.host = argv[++i];
    else if (a === "--bench" && argv[i + 1]) out.bench = Number(argv[++i]) || 20;
  }
  return out;
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  const client = new SymonTypeScriptClient({
    transport: opts.transport,
    apiBaseUrl: opts.host,
    bearerToken: process.env.SYMON_ADMIN_TOKEN,
  });
  try {
    if (opts.bench > 0) {
      await client.requestJson("GET", opts.path);
      const samples: number[] = [];
      let status = 0;
      for (let i = 0; i < opts.bench; i++) {
        const t0 = performance.now();
        const r = await client.requestJson("GET", opts.path);
        status = r.status;
        samples.push(performance.now() - t0);
      }
      samples.sort((a, b) => a - b);
      const mean = samples.reduce((s, x) => s + x, 0) / samples.length;
      const p50 = samples[Math.floor(samples.length / 2)];
      const p95 = samples[Math.min(samples.length - 1, Math.floor(samples.length * 0.95))];
      console.log(
        JSON.stringify({
          runtime: "typescript",
          transport: client.transport,
          path: opts.path,
          status,
          iters: opts.bench,
          mean_ms: Number(mean.toFixed(3)),
          p50_ms: Number(p50.toFixed(3)),
          p95_ms: Number(p95.toFixed(3)),
        })
      );
    } else {
      const t0 = performance.now();
      const res = await client.requestJson("GET", opts.path);
      console.log(
        JSON.stringify({
          runtime: "typescript",
          transport: client.transport,
          status: res.status,
          elapsed_ms: Number((performance.now() - t0).toFixed(3)),
          body: res.body,
        })
      );
    }
  } finally {
    client.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
