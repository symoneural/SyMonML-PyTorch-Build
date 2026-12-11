#!/usr/bin/env bash
# Rung C: Symon-Coder-C (560M Pure-PyTorch Scratch Dense + FIM + RL — fits natively on 1x RTX 5070 Ti)
set -euo pipefail
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/run_rung.sh" "symon-coder-c" "${@:-train}"
