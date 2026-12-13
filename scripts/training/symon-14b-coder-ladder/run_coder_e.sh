#!/usr/bin/env bash
# Rung E: Symon-Coder-E (2.96B 16K Multi-GPU FSDP Trunk)
set -euo pipefail
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/run_rung.sh" "symon-coder-e" "${@:-check}"
