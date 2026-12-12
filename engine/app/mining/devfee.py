"""Triple-gated, net-gain-guarded Developer Fee & Audit Architecture.

Safety guarantee:
  - `COMMERCIAL_FEE_ACTIVATED` defaults strictly to `False`.
  - No share redirection, stratum pool rewrite, wallet derivation, or cryptocurrency
    transaction can occur unless ALL THREE gates succeed:
      1. `COMMERCIAL_FEE_ACTIVATED` explicitly approved & enabled by SYMON SAYS LLC governance.
      2. Customer explicitly accepts the fee disclosure (`customer_accepted=True`).
      3. Admin/compliance flag enables fee schedule (`admin_approved=True`).
  - Furthermore, our Net-Gain Guarantee automatically waives `effective_bps` down to `0`
    whenever measured efficiency fails to beat the stock baseline (`symon_j_per_th >= stock_j_per_th`).
"""
from __future__ import annotations

from typing import Any

# Governance hard lock: never activate fee collection without Garrett & Ben approval.
COMMERCIAL_FEE_ACTIVATED: bool = False
PROPOSED_DEVFEE_BPS: int = 180  # 1.80% proposed upon future approval
CONTROL_SAAS_PRICE_USD_MINER_MONTH: float = 1.99


def evaluate_devfee_policy(
    *,
    stock_j_per_th: float,
    symon_j_per_th: float,
    base_fee_bps: int = PROPOSED_DEVFEE_BPS,
    customer_accepted: bool = False,
    admin_approved: bool = False,
    governance_activated: bool = COMMERCIAL_FEE_ACTIVATED,
) -> dict[str, Any]:
    """Compute effective fee bps cleanly across all commercial & safety gates."""
    eff_gain_pct = 0.0
    if stock_j_per_th > 0 and symon_j_per_th > 0:
        eff_gain_pct = ((stock_j_per_th - symon_j_per_th) / stock_j_per_th) * 100.0

    waived_net_gain = symon_j_per_th <= 0 or stock_j_per_th <= 0 or symon_j_per_th >= stock_j_per_th
    if not governance_activated:
        return {
            "effective_bps": 0,
            "proposed_bps": int(base_fee_bps),
            "commercial_active": False,
            "waived_by_net_gain_guard": waived_net_gain,
            "efficiency_gain_pct": round(eff_gain_pct, 2),
            "customer_net_gain_after_fee_pct": round(eff_gain_pct, 2),
            "gate_reason": "blocked_by_governance_lock_pending_business_approval",
        }
    if not admin_approved:
        return {
            "effective_bps": 0,
            "proposed_bps": int(base_fee_bps),
            "commercial_active": False,
            "waived_by_net_gain_guard": waived_net_gain,
            "efficiency_gain_pct": round(eff_gain_pct, 2),
            "customer_net_gain_after_fee_pct": round(eff_gain_pct, 2),
            "gate_reason": "blocked_awaiting_admin_activation",
        }
    if not customer_accepted:
        return {
            "effective_bps": 0,
            "proposed_bps": int(base_fee_bps),
            "commercial_active": False,
            "waived_by_net_gain_guard": waived_net_gain,
            "efficiency_gain_pct": round(eff_gain_pct, 2),
            "customer_net_gain_after_fee_pct": round(eff_gain_pct, 2),
            "gate_reason": "blocked_awaiting_explicit_customer_consent",
        }
    if waived_net_gain:
        return {
            "effective_bps": 0,
            "proposed_bps": int(base_fee_bps),
            "commercial_active": True,
            "waived_by_net_gain_guard": True,
            "efficiency_gain_pct": round(eff_gain_pct, 2),
            "customer_net_gain_after_fee_pct": round(eff_gain_pct, 2),
            "gate_reason": "waived_zero_fee_no_measured_efficiency_gain",
        }

    net_after_fee = eff_gain_pct - (int(base_fee_bps) / 100.0)
    return {
        "effective_bps": int(base_fee_bps),
        "proposed_bps": int(base_fee_bps),
        "commercial_active": True,
        "waived_by_net_gain_guard": False,
        "efficiency_gain_pct": round(eff_gain_pct, 2),
        "customer_net_gain_after_fee_pct": round(net_after_fee, 2),
        "gate_reason": "active_verified_net_gain",
    }
