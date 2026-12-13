#!/usr/bin/env bash
# Final Flagship Rung: Symon-14B-Coder (14.04B Cluster FSDP Scratch + Code FIM + Unit-Test RL)
set -euo pipefail
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/run_rung.sh" "symon-14b-coder" "${@:-check}"
