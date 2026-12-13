#!/usr/bin/env bash
# Rung A: Symon-Coder-A (322M 4K Code SFT + DPO — live on RTX 5070 Ti)
set -euo pipefail
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/run_rung.sh" "symon-coder-a" "${@:-check}"
