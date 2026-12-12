# Symon Mining Systems — Developer Fee & Commercial Licensing Proposal (For Garrett & Ben Review)

**Status:** `[PROPOSAL — UNACTIVATED]`  
**Hard Constraint:** Developer-fee collection is **HARD-DISABLED (`fee_enabled = false`, `fee_bps = 0`)** in all binaries and API endpoints until BOTH explicit customer consent AND formal Garrett/Ben commercial authorization (`BRQ-MINING-01`) are enacted.

---

## 1. Competitor Fee Benchmark (Researched 2026-12-12)

| Provider | Firmware Model | Dev Fee / Subscription | Lock-In / Mechanics | Known Customer Friction |
| :--- | :--- | :--- | :--- | :--- |
| **Braiins OS+** | OpenWrt-derived OS + Rust core + gRPC API | **2.0% – 2.5%** dev fee (waived/offset on Braiins Pool via `0%` pool fee) | Requires online authorization handshakes (~12h grace) + proprietary dev-fee slices | Customers dislike unexpected offline power penalties & closed autotuner fee binaries |
| **LuxOS** | Custom C/Linux image + Commander fleet suite | **2.8%** dev fee | Fleet manager free tier (`Commander Lite`) + paid `Commander Pro` | Higher `2.8%` gross fee squeezes older `23–29 J/TH` fleets during tight hashprice cycles |
| **Vnish** | Embedded Linux image + web UI | **2.0% – 2.8%** dev fee | Pool redirect slicing inside closed mining engine; bulk discounts for huge farms | Opaque share-accounting auditability; binary security skepticism |
| **Symon Proposed** | **Symon Mining OS + Symon Mining Control** | **Dual Track:** **`1.8%` (`180 bps`) Net-Gain-Guarded Fee** on custom OS OR **`\$1.99/miner/mo`** on stock/locked fleets | Explicit consent hash + live share-ledger audit CSV + auto-waiver if autotune fails to improve `J/TH` over stock baseline | Zero hidden packets, open audit ledger, works legally on locked fleets via vendor APIs |

---

## 2. Auditable Developer-Fee Architecture (`symon_minerd_ctl` & `engine/app/mining/devfee.py`)

1. **Zero Silent Redirects:** By default (`DEFAULT_FEE_ENABLED=0`), `symon-minerd-ctl` submits `100.00%` of work to Customer Pool #1/#2/#3.
2. **Explicit Acceptance Token (`consent_hash`):** Fee allocation cannot even initialize in software unless the operator signs/accepts disclosed fee percentage (`fee_bps`), dev pool target, and billing identity, generating a verifiable receipt stored on-device and in `Symon Mining Control`.
3. **Verifiable Time/Difficulty-Weighted Accounting:** Logs exact `(window_seconds, fee_seconds, shares_customer, shares_fee, actual_bps)` alongside pre-tune vs post-tune `W/TH` efficiency delta so customers can cryptographically audit fee fairness (`actual_bps <= disclosed_bps`).
4. **Auto-Suspend When Efficiency Gains Are Negative:** If autotuning yields `J/TH >= stock_J_per_TH` (e.g., thermal throttling prevents efficiency savings), Symon automatically suspends the fee slice for that window.

---

## 3. Compliance, Tax & Accounting Checklist for Garrett & Ben (`BRQ-MINING-01`)

- **Revenue Recognition:** Disclosed firmware dev-fee crypto receipts vs fiat SaaS fleet management (`\$1.99/miner/mo` billed cleanly via Stripe Managed Payments!).
- **Tax & Custody:** Receiving cryptocurrency dev-fee shares directly triggers ordinary business income valuation at receipt timestamp + capital gain/loss tracking on liquidation -> **recommended custody:** corporate Coinbase Prime / Anchorage / Fireblocks or dedicated audited multisig ledger ONLY after Ben approves accounting policy.
- **Consumer Disclosure:** Explicit click-through disclosure in UI/API matching FTC & state digital services rules (exact fee %, net-benefit disclosure, 1-click revert to stock).
- **Sanctions / KYC (OFAC/FinCEN):** Fleet management SaaS & commercial licensing customers screened cleanly under standard US LLC billing KYC (`Stripe`).
