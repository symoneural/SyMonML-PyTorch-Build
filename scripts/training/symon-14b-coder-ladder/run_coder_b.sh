#!/usr/bin/env bash
# Rung B: Symon-Coder-B (322M FIM + Unit-Test Execution RL — runs next on RTX 5070 Ti)
set -euo pipefail
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/run_rung.sh" "symon-coder-b" "${@:-fim-rl}"
