# SyMoNeuRaL Documentation Index

Each Symon model is cleanly isolated across documentation (`docs/<model>.md`), the unified CLI commissioning entrypoint (`scripts/symon_model_ops.sh <model>`), training workspaces (`training/<model>/`), and per-model live monitoring pages (`/portal/models/<model>/`).

- **A2 Engineering PDFs:** [Symon_Model_Roadmap_and_Repo_Plan.pdf](../training/docs/Symon_Model_Roadmap_and_Repo_Plan.pdf) (LLM Lineup) · [Symon_Imager_Vision_Roadmap_and_Plan.pdf](../training/docs/Symon_Imager_Vision_Roadmap_and_Plan.pdf) (Imager + Vision Lineup)

## 1. Symon Model Lineup

| Model ID | Engine | Status | Setup Guide | Scripts | Live Web Monitor |
| --- | --- | --- | --- | --- | --- |
| `symon-14b-coder` | `transformer_torch` | `active_ladder` (`B/C DONE, E 2.96B LIVE`) | — | `scripts/symon_model_ops.sh symon-14b-coder` | `/portal/models/symon-14b-coder/` |
| `symon-322m-instruct` | `transformer_torch` | `active_local` | — | `scripts/symon_model_ops.sh symon-322m-instruct` | `/portal/models/symon-322m-instruct/` |

## MCP & API Inputs vs. Outputs
- See [mcp-architecture.md](mcp-architecture.md) for how **MCP Inputs** (`bridges/mcp-inputs/`, Symon as Client), **MCP Outputs** (`bridges/mcp-outputs/symon-mcp/`, Symon as Server), **API Inputs** (`engine/api/inputs/`), and **API Outputs** (`engine/api/outputs/`) are separated.

## Commissioning Workflow Summary
1. Follow `docs/<model>.md` and run `bash scripts/symon_model_ops.sh <model> preflight` through `commission`.
2. Watch live GPU feedback, host hardware specs, loss curves, samples, and logs in `/portal/models/<model>/` (monitoring-only WebUI).
3. Once verified, activate the model in **Administration -> Models** (`/administration/models/`).

## Platform Architecture, Network & Client Guides
- [ARCHITECTURE.md](ARCHITECTURE.md) — Current serving topology: Caddy -> Flask portal `:8000` -> FastAPI engine on a Unix socket -> `Symon 27B` in `symon-stdio` over stdin/stdout; Stripe webhook edge `:9100`; MCP gateways over `stdio`. For what is loaded right now, see [symon-27b.md §4](symon-27b.md#4-what-is-live-and-how-to-check-it).
- `docs/NETWORK-INFO.md` *(local gitignored host network guide)* — Verified WireGuard (`wg0` / TP-Link Archer BE11000 Pro) split-route fix (`pref 10151`/`10152`), Spectrum WAN gateway/ports, DNS records (`*.symoneural.com`), Caddy routes, and remote client access matrix (secrets redacted).
- Companion Native Apps & Blueprints:
  - **SymonControl (iOS)** — [`portal/app/apple/`](../portal/app/apple/) (`SymonControl.ipa`)
  - **Model & Vision Roadmaps** — [`training/docs/`](../training/docs/) (`Symon_Model_Roadmap_and_Repo_Plan.pdf`, `Symon_Imager_Vision_Roadmap_and_Plan.pdf`)
  - **SYMONFLEX Provenance, Network & Local AI Package** — `docs/SYMONFLEX/` *(local gitignored provenance archive)* (`01..05` ownership/GGUF proofs, `local ai decision.{pdf,docx}`, `NetworkInfo.docx`, `SyMoNeuRaL-Network-Information-Sheet.{md,pdf}`)
