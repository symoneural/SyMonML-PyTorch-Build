#!/usr/bin/env bash
# First-time password & one-time invite helper for SyMoNeuRaL /administration
set -euo pipefail
API_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "${API_DIR}/set_password.py" "$@"
