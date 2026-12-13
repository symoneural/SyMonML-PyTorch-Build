#!/usr/bin/env bash
# ==============================================================================
# stripe_setup.sh — 100% CLI Backend Stripe Setup for SyMoNeuRaL Token Packs
# ==============================================================================
# Follows Stripe best practices:
#   - Uses `stripe whoami --format json` (not `stripe config --list`)
#   - Recommends an isolated Stripe Sandbox (`stripe sandbox create`) for dev/test
#   - Uses Restricted API Keys (`rk_test_...` / `rk_live_...`) over full `sk_*` keys
#   - Stores all secrets outside Git in ~/.config/symon/stripe.env (chmod 600)
#
# Usage:
#   1. Create or sign into an isolated Stripe Sandbox:
#        stripe login               # or: stripe sandbox create
#   2. Create Starter ($9) / Pro ($24) / Studio ($59) Products & Prices:
#        bash ~/SymonStack/engine/api/stripe_setup.sh --sandbox
#   3. Forward required webhooks locally (completed + async_payment_succeeded/failed + refunds/disputes):
#        stripe listen --events checkout.session.completed,checkout.session.async_payment_succeeded,checkout.session.async_payment_failed,charge.refunded,charge.dispute.created \
#                      --forward-to http://127.0.0.1:9100/api/billing/webhook
#      Paste the printed `whsec_...` into STRIPE_WEBHOOK_SECRET in ~/.config/symon/stripe.env.
# ==============================================================================
set -euo pipefail

if ! command -v stripe >/dev/null 2>&1; then
    echo "ERROR: Stripe CLI (stripe) not found on PATH." >&2
    exit 1
fi

MODE="sandbox"
if [[ "${1:-}" == "--live" ]]; then
    MODE="live"
fi

ENV_DIR="${HOME}/.config/symon"
ENV_FILE="${ENV_DIR}/stripe.env"
mkdir -p "${ENV_DIR}"
chmod 700 "${ENV_DIR}"

echo "=== SyMoNeuRaL Stripe CLI Setup (mode=${MODE}) ==="
echo "Checking Stripe CLI authentication via 'stripe whoami --format json'..."
WHOAMI_JSON="$(stripe whoami --format json)"
echo "${WHOAMI_JSON}" | python3 -c 'import json,sys; d=json.load(sys.stdin); print("Authenticated as:", d.get("account_id") or d.get("display_name") or d)'

LIVE_FLAG=()
if [[ "${MODE}" == "live" ]]; then
    LIVE_FLAG=(--live)
    echo "WARNING: Running in LIVE MODE! Press Ctrl+C within 5s to abort..."
    sleep 5
fi

create_pack() {
    local name="$1"
    local desc="$2"
    local cents="$3"
    local prod_json price_json prod_id price_id

    prod_json="$(stripe products create "${LIVE_FLAG[@]}" \
        --name "${name}" \
        --description "${desc}" \
        --tax-code "txcd_10105001")"
    prod_id="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' <<< "${prod_json}")"

    price_json="$(stripe prices create "${LIVE_FLAG[@]}" \
        --product "${prod_id}" \
        --unit-amount "${cents}" \
        --currency usd)"
    price_id="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' <<< "${price_json}")"
    echo "${price_id}"
}

create_subscription_pack() {
    local name="$1"
    local desc="$2"
    local cents="$3"
    local prod_json price_json prod_id price_id

    prod_json="$(stripe products create "${LIVE_FLAG[@]}" \
        --name "${name}" \
        --description "${desc}" \
        --tax-code "txcd_10105001")"
    prod_id="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' <<< "${prod_json}")"

    price_json="$(stripe prices create "${LIVE_FLAG[@]}" \
        --product "${prod_id}" \
        --unit-amount "${cents}" \
        --currency usd \
        --recurring.interval month)"
    price_id="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' <<< "${price_json}")"
    echo "${price_id}"
}

echo "Creating Stripe Products & Prices..."
PRICE_STARTER="$(create_pack "SyMoNeuRaL Starter Pack (350k Tokens)" "350,000 SymonChat tokens" 900)"
PRICE_PRO="$(create_pack "SyMoNeuRaL Pro Pack (1.2M Tokens)" "1,200,000 SymonChat tokens" 2400)"
PRICE_POWER="$(create_pack "SyMoNeuRaL Studio Pack (3.5M Tokens)" "3,500,000 SymonChat tokens" 5900)"
PRICE_PRO_MONTHLY="$(create_subscription_pack "SyMoNeuRaL Pro Monthly (900k Tokens/mo)" "900,000 SymonChat tokens renewed monthly" 1900)"

echo "  STRIPE_PRICE_STARTER     = ${PRICE_STARTER}"
echo "  STRIPE_PRICE_PRO         = ${PRICE_PRO}"
echo "  STRIPE_PRICE_POWER       = ${PRICE_POWER}"
echo "  STRIPE_PRICE_PRO_MONTHLY = ${PRICE_PRO_MONTHLY}"

EXISTING_KEY=""
EXISTING_WH=""
if [[ -f "${ENV_FILE}" ]]; then
    EXISTING_KEY="$(grep -E '^STRIPE_(API|SECRET)_KEY=' "${ENV_FILE}" | head -n1 | cut -d= -f2- || true)"
    EXISTING_WH="$(grep '^STRIPE_WEBHOOK_SECRET=' "${ENV_FILE}" | head -n1 | cut -d= -f2- || true)"
fi

if [[ -z "${EXISTING_KEY}" ]]; then
    KEY_PREFIX="rk_test_"
    [[ "${MODE}" == "live" ]] && KEY_PREFIX="rk_live_"
    echo "Recommended: Create a Restricted API Key (${KEY_PREFIX}...) with Checkout Sessions Write + Products/Prices Read."
    read -r -s -p "Paste your Stripe ${MODE^^} Restricted API Key (${KEY_PREFIX}...): " EXISTING_KEY
    echo ""
fi

cat > "${ENV_FILE}" <<EOF
# SyMoNeuRaL Stripe Backend Config (mode=${MODE}) — NEVER commit this file!
STRIPE_API_KEY=${EXISTING_KEY}
STRIPE_WEBHOOK_SECRET=${EXISTING_WH}
STRIPE_PRICE_SCHEMA=v2
STRIPE_PRICE_STARTER=${PRICE_STARTER}
STRIPE_PRICE_PRO=${PRICE_PRO}
STRIPE_PRICE_POWER=${PRICE_POWER}
STRIPE_PRICE_PRO_MONTHLY=${PRICE_PRO_MONTHLY}
EOF
chmod 600 "${ENV_FILE}"

echo ""
echo "[OK] Wrote ${ENV_FILE} (chmod 600)."
echo "Required next step — start webhook forwarding and set STRIPE_WEBHOOK_SECRET:"
echo "  stripe listen --events checkout.session.completed,checkout.session.async_payment_succeeded,checkout.session.async_payment_failed \\"
echo "                --forward-to http://127.0.0.1:9100/api/billing/webhook"
