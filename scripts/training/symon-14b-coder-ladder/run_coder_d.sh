#!/usr/bin/env bash
# Rung D: Symon-Coder-D (1.16B Scratch Dense 8K w/ 94 GiB RAM CPU-Offloaded AdamW — max single-PC scale)
set -euo pipefail
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/run_rung.sh" "symon-coder-d" "${@:-train}"
