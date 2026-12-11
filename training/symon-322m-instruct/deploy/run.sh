#!/usr/bin/env bash
# Export & local OpenAI API serving for symon-322m-instruct
# Usage:
#   bash run.sh export [args...]   # Export best.pt -> Symon SafeTensors & GGUF (F16/Q8_0/Q4_K_M)
#   bash run.sh serve  [args...]   # Serve local checkpoint via standalone OpenAI API
set -euo pipefail
DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODE="${1:-export}"
shift 2>/dev/null || true

case "${MODE}" in
    export) exec bash "${DEPLOY_DIR}/run_export.sh" "$@" ;;
    serve)  exec bash "${DEPLOY_DIR}/run_serve.sh" "$@" ;;
    *)
        echo "symon-322m-instruct deploy · HF Export, GGUF Quantize & Local OpenAI API"
        echo "Usage: bash $0 {export|serve} [extra args...]"
        ;;
esac
