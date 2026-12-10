#!/usr/bin/env bash
# GRPO Verifiable-Reward Reasoning RL — Live Engine Runner for symon-14b-think
set -euo pipefail
GRPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${GRPO_DIR}/../../.." && pwd)"
exec bash "${STACK_ROOT}/scripts/symon-14b-think/03_train.sh" "${1:-smoke}"
