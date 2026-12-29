#!/usr/bin/env bash
# Compiles SyMoNeuRaL RavenCalc Beta C++ zero-HTTP stdio quantitative engine.
set -euo pipefail
RC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p "${RC_DIR}/bin"
g++ -O3 -march=native -std=c++17 -Wall -Wextra -Werror \
  "${RC_DIR}/native/raven_calc_core.cpp" \
  -o "${RC_DIR}/bin/raven-calc"
ls -lh "${RC_DIR}/bin/raven-calc"
printf '{"id":"1","op":"ping"}\n{"id":"2","op":"kalshi_price","win_prob":0.64,"ask_cents":52,"bid_cents":50,"qty":10,"bankroll_cents":50000}\n{"id":"3","op":"shutdown"}\n' \
  | "${RC_DIR}/bin/raven-calc"
