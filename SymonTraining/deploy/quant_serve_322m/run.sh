#!/usr/bin/env bash
# Track 13 · Benchmark, GGUF Quantize & Local OpenAI API — Self-healing launcher stub
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"
source "$ROOT_DIR/deploy/env.sh"
ensure_env core
echo "========================================================================"
echo "Track 13 · Benchmark, GGUF Quantize & Local OpenAI API"
echo "Status   : [PLANNED] — follow deploy/quant_serve_322m/checklist.md to unlock"
echo "Target   : `deploy/quant_serve_322m/checkpoints/sft_322m_q4_k_m.gguf` (`~200 MB`, `> 120 tok/s`) + `eval_report.json`"
echo "========================================================================"
