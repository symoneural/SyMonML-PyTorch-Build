/**
 * Symon 27B key metrics (source attribution preserved in model NOTICE/license files).
 */
export const ARENA_COMMISSIONING = {
  title: "Symon 27B",
  subtitle: "Single-GPU workstation inference · Chat, Code, Sigils & Tools.",
  hardware: "RTX 5070 Ti 16GB",
  stage: "Live Production",
  winner: {
    id: "symon-27b",
    name: "Symon 27B",
    badge: "27B Model",
    params: "27B",
    quant: "IQ4_XS",
    contextWindow: "8,192",
    baseContextCapability: "262K",
    vramUsedMib: 14084,
    vramTotalMib: 16303,
    genTokPerSec: 50.0,
    peakTokPerSec: 51.7,
    promptTokPerSec: 394.7,
    directTtftSec: 0.25,
    arenaPassed: 12,
    arenaTotal: 12,
    stripeHmacOk: true,
    jsonStrictOk: true,
  },
  gates: [
    "12 / 12 Coding",
    "~50 tok/s",
    "<0.3s TTFT",
    "8,192 Live Context",
    "14.1 GB VRAM",
    "Strict JSON",
  ],
};
