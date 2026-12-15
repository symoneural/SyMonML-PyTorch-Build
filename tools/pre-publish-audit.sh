#!/usr/bin/env bash
# tools/pre-publish-audit.sh -- run before every push to the PUBLIC origin; blocks secrets and forbidden files.
#   bash tools/pre-publish-audit.sh                    # the commits `git push` would send (@{upstream}..HEAD)
#   bash tools/pre-publish-audit.sh --range A..B       # any range, e.g. re-audit what was already pushed
#   bash tools/pre-publish-audit.sh --tree             # every tracked file at HEAD
# Exit 0 = OK to push, 1 = blocked, 2 = usage/git error. Details: tools/pre_publish_audit.py
set -euo pipefail
cd "$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)"
exec python3 -I tools/pre_publish_audit.py "$@"
