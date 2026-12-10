#!/usr/bin/env bash
# Track 11 · Full-Weight Assistant-Masked Chat SFT (322M)
# Usage:
#   bash run.sh smoke       # ~3 min 100-step Chat SFT smoke test
#   bash run.sh full        # ~3.5 hr 3,000-step Chat SFT on 60k dialogues
#   bash run.sh overnight   # FineWeb cooldown + 3,000-step Chat SFT + HF/GGUF export
#   bash run.sh 2day        # Extended FineWeb + 4,000-step Chat SFT + HF/GGUF export
set -euo pipefail
SFT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODE="${1:-help}"
shift 2>/dev/null || true

case "${MODE}" in
    smoke)     exec bash "${SFT_DIR}/run_smoke.sh" "$@" ;;
    full)      exec bash "${SFT_DIR}/run_sft_full.sh" "$@" ;;
    overnight) exec bash "${SFT_DIR}/run_overnight_chat.sh" "$@" ;;
    2day)      exec bash "${SFT_DIR}/run_2day_pipeline.sh" "$@" ;;
    *)
        echo "Track 11 · Full-Weight Assistant-Masked Chat SFT (322M)"
        echo "Usage: bash $0 {smoke|full|overnight|2day} [extra train_sft.py args...]"
        echo "  smoke      100 steps, 2k dialogues (~3 min)"
        echo "  full       3,000 steps, 60k dialogues (~3.5 hr)"
        echo "  overnight  FineWeb cooldown + Chat SFT + GGUF export (~5-6 hr)"
        echo "  2day       Extended FineWeb + 4,000-step Chat SFT + GGUF export (~28-36 hr)"
        ;;
esac
