# SyMoNeuRaL Documentation Index

Each Symon model is cleanly isolated across documentation (`docs/<model>.md`), CLI commissioning scripts (`scripts/<model>/`), training workspaces (`training/<model>/`), and per-model live monitoring pages (`/portal/models/<model>/`).

## Per-Model Setup & Commissioning Guides

| Model ID | Engine | Status | Setup Guide | Scripts | Live Web Monitor |
| --- | --- | --- | --- | --- | --- |
| `symon-0.5b-nano` | `transformer_torch` | `planned_recipe` | [docs/symon-0.5b-nano.md](symon-0.5b-nano.md) | `scripts/symon-0.5b-nano/` | `/portal/models/symon-0.5b-nano/` |
| `symon-2b-bit` | `bitnet_158` | `planned_recipe` | [docs/symon-2b-bit.md](symon-2b-bit.md) | `scripts/symon-2b-bit/` | `/portal/models/symon-2b-bit/` |
| `symon-14b-core` | `transformer_torch` | `planned_recipe` | [docs/symon-14b-core.md](symon-14b-core.md) | `scripts/symon-14b-core/` | `/portal/models/symon-14b-core/` |
| `symon-14b-think` | `transformer_torch` | `planned_recipe` | [docs/symon-14b-think.md](symon-14b-think.md) | `scripts/symon-14b-think/` | `/portal/models/symon-14b-think/` |
| `symon-14b-coder` | `transformer_torch` | `planned_recipe` | [docs/symon-14b-coder.md](symon-14b-coder.md) | `scripts/symon-14b-coder/` | `/portal/models/symon-14b-coder/` |
| `symon-21b-a3.6b-pro` | `transformer_torch` | `planned_recipe` | [docs/symon-21b-a3.6b-pro.md](symon-21b-a3.6b-pro.md) | `scripts/symon-21b-a3.6b-pro/` | `/portal/models/symon-21b-a3.6b-pro/` |
| `symon-8b-flow` | `hybrid_mamba` | `planned_recipe` | [docs/symon-8b-flow.md](symon-8b-flow.md) | `scripts/symon-8b-flow/` | `/portal/models/symon-8b-flow/` |
| `symon-12b-vision` | `multimodal_omni` | `planned_recipe` | [docs/symon-12b-vision.md](symon-12b-vision.md) | `scripts/symon-12b-vision/` | `/portal/models/symon-12b-vision/` |
| `symon-7b-omni` | `multimodal_omni` | `planned_recipe` | [docs/symon-7b-omni.md](symon-7b-omni.md) | `scripts/symon-7b-omni/` | `/portal/models/symon-7b-omni/` |
| `symon-322m-instruct` | `transformer_torch` | `active_local` | [docs/symon-322m-instruct.md](symon-322m-instruct.md) | `scripts/symon-322m-instruct/` | `/portal/models/symon-322m-instruct/` |

## MCP & API Inputs vs. Outputs
- See [mcp-architecture.md](mcp-architecture.md) for how **MCP Inputs** (`bridges/mcp-inputs/`, Symon as Client), **MCP Outputs** (`bridges/mcp-outputs/symon-mcp/`, Symon as Server), **API Inputs** (`engine/api/inputs/`), and **API Outputs** (`engine/api/outputs/`) are separated.

## Commissioning Workflow Summary
1. Follow `docs/<model>.md` and run `bash scripts/<model>/01_preflight.sh` through `05_commission.sh`.
2. Watch live GPU feedback, host hardware specs, loss curves, samples, and logs in `/portal/models/<model>/` (monitoring-only WebUI).
3. Once verified, activate the model in **Administration -> Models** (`/administration/models/`).
