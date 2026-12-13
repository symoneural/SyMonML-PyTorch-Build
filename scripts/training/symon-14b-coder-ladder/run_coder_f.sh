#!/usr/bin/env bash
# Rung F: Symon-Coder-F (6.93B 32K 8xH100 FSDP Node Trunk)
set -euo pipefail
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/run_rung.sh" "symon-coder-f" "${@:-check}"
