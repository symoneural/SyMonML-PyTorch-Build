# PromptVault — Product Specification

- **Application ID:** `promptvault` (`com.symonsays.promptvault`) · **Version:** `1.0 (1)`
- **Target Devices:** iPhone (iOS 17+) & iPad (iPadOS 17+ universal orientations)
- **Customer Problem:** AI engineers, researchers, and technical writers routinely leak sensitive credentials, proprietary specs, and internal code into third-party web chatboxes, and lack an offline tool for comparing token budgets, per-model costs, and prompt revisions without sending drafts to the cloud.
- **Core Features (100% Offline Deterministic Core):**
  1. **Parameterized Prompt Vault (`PromptVaultStore`, `PromptTemplateEngine`):** Offline-first local vault with `{{variable}}` extraction, live variable rendering, missing-variable validation, revision snapshots, and Markdown/JSON export.
  2. **Secret & PII Leak Guard (`SecretLeakScanner`):** Deterministic local pattern scanner that flags leaked API keys, bearer tokens, private keys, emails, and SSN-like patterns with one-tap redaction before any prompt leaves the device.
  3. **Offline Token & Cost Matrix (`TokenCostEngine`):** Simultaneous offline token estimation and per-run / batch cost comparison across Frontier (Claude, GPT, o3-mini, Gemini) and Symon 27B (Strict-Local $0.00 & Cloud Eval) models, including context-window utilization.
  4. **Prompt Revision Diff (`PromptDiffEngine`):** Line-level LCS diffing between saved revisions or arbitrary prompt drafts, displaying added/removed lines, token deltas, and cost deltas per model.
  5. **Strict-Local SymonKit Execution (`StrictLocalEvalTabView`):** Air-gapped Strict-Local mode enabled by default; optional explicit opt-in to run Symon 27B evaluation calls against a user-configured local or SymonStack host via `SymonKit`.
