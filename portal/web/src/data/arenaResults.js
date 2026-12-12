/**
 * Symon 27B key metrics (source attribution preserved in model NOTICE/license files).
 */
export const ARENA_COMMISSIONING = {
  title: "Symon 27B",
  subtitle: "Single-GPU workstation inference · Chat, Code, Sigils & Tools.",
  hardware: "RTX 5070 Ti 16GB",
  stage: "Commissioning",
  winner: {
    id: "symon-27b",
    name: "Symon 27B",
    badge: "27B Model",
    params: "27B",
    quant: "IQ4_XS",
    contextWindow: "262K",
    vramUsedMib: 14084,
    vramTotalMib: 16303,
    genTokPerSec: 51.55,
    peakTokPerSec: 51.72,
    promptTokPerSec: 394.7,
    directTtftSec: 0.16,
    arenaPassed: 12,
    arenaTotal: 12,
    stripeHmacOk: true,
    jsonStrictOk: true,
  },
  gates: [
    "12 / 12 Coding",
    "51.5 tok/s",
    "0.16s TTFT",
    "262K Context",
    "13.8 GB VRAM",
    "Strict JSON",
  ],
};
