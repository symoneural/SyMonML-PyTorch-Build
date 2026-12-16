# SyMoNeuRaL Documentation Index

Each Symon model is cleanly isolated across documentation (`docs/<model>.md`), the unified CLI commissioning entrypoint (`scripts/symon_model_ops.sh <model>`), training workspaces (`training/<model>/`), and per-model live monitoring pages (`/portal/models/<model>/`).

- **A2 Engineering PDFs:** [Symon_Model_Roadmap_and_Repo_Plan.pdf](../training/docs/Symon_Model_Roadmap_and_Repo_Plan.pdf) (LLM Lineup) · [Symon_Imager_Vision_Roadmap_and_Plan.pdf](../training/docs/Symon_Imager_Vision_Roadmap_and_Plan.pdf) (Imager + Vision Lineup)

## 1. Symon LLM Lineup (10 Models · 4 Shared Engines)

| Model ID | Engine | Status | Setup Guide | Scripts | Live Web Monitor |
| --- | --- | --- | --- | --- | --- |
| `symon-0.5b-nano` | `transformer_torch` | `engine_ready` | [docs/symon-0.5b-nano.md](symon-0.5b-nano.md) | `scripts/symon_model_ops.sh symon-0.5b-nano` | `/portal/models/symon-0.5b-nano/` |
| `symon-2b-bit` | `bitnet_158` | `engine_ready` | [docs/symon-2b-bit.md](symon-2b-bit.md) | `scripts/symon_model_ops.sh symon-2b-bit` | `/portal/models/symon-2b-bit/` |
| `symon-14b-core` | `transformer_torch` | `engine_ready` | [docs/symon-14b-core.md](symon-14b-core.md) | `scripts/symon_model_ops.sh symon-14b-core` | `/portal/models/symon-14b-core/` |
| `symon-14b-think` | `transformer_torch` | `engine_ready` | [docs/symon-14b-think.md](symon-14b-think.md) | `scripts/symon_model_ops.sh symon-14b-think` | `/portal/models/symon-14b-think/` |
| `symon-14b-coder` | `transformer_torch` | `active_ladder` (`B/C DONE, E 2.96B LIVE`) | [docs/symon-14b-coder.md](symon-14b-coder.md) | `scripts/symon_model_ops.sh symon-14b-coder` | `/portal/models/symon-14b-coder/` |
| `symon-21b-a3.6b-pro` | `transformer_torch` | `engine_ready` | [docs/symon-21b-a3.6b-pro.md](symon-21b-a3.6b-pro.md) | `scripts/symon_model_ops.sh symon-21b-a3.6b-pro` | `/portal/models/symon-21b-a3.6b-pro/` |
| `symon-8b-flow` | `hybrid_mamba` | `engine_ready` | [docs/symon-8b-flow.md](symon-8b-flow.md) | `scripts/symon_model_ops.sh symon-8b-flow` | `/portal/models/symon-8b-flow/` |
| `symon-12b-vision` | `multimodal_omni` | `engine_ready` | [docs/symon-12b-vision.md](symon-12b-vision.md) | `scripts/symon_model_ops.sh symon-12b-vision` | `/portal/models/symon-12b-vision/` |
| `symon-7b-omni` | `multimodal_omni` | `engine_ready` | [docs/symon-7b-omni.md](symon-7b-omni.md) | `scripts/symon_model_ops.sh symon-7b-omni` | `/portal/models/symon-7b-omni/` |
| `symon-322m-instruct` | `transformer_torch` | `active_local` | [docs/symon-322m-instruct.md](symon-322m-instruct.md) | `scripts/symon_model_ops.sh symon-322m-instruct` | `/portal/models/symon-322m-instruct/` |

## 2. Symon Imager + Vision Lineup (10 Models · Shared Visual & Diffusion Core `.safetensors`)

Prioritized ASAP build order (`scripts/symon_watchdog.py --pipeline imager_asap_v1`): **#1 `symon-sticker`** (seeds `symon_vision_core.safetensors`) → **#2 `symon-upscale`** → **#3 `symon-generate`** (seeds `symon_{vae,unet}_core.safetensors`) → **#4 `symon-restyle`**.

| # | Model ID | I/O | Wave / Priority | Engine | Setup Guide | Scripts | Live Web Monitor |
| :-: | --- | --- | --- | --- | --- | --- | --- |
| 01 | `symon-restore` | `IMAGE -> IMAGE` | `A / FIRST · P5` | `vision_cnn` | [docs/symon-restore.md](symon-restore.md) | `scripts/symon_model_ops.sh symon-restore` | `/portal/models/symon-restore/` |
| 02 | `symon-upscale` | `IMAGE -> 2x IMAGE` | `B / NEXT · ASAP #2` | `vision_cnn` | [docs/symon-upscale.md](symon-upscale.md) | `scripts/symon_model_ops.sh symon-upscale` | `/portal/models/symon-upscale/` |
| 03 | `symon-sticker` | `IMAGE -> PNG` | `A / FIRST · ASAP #1` | `vision_cnn` | [docs/symon-sticker.md](symon-sticker.md) | `scripts/symon_model_ops.sh symon-sticker` | `/portal/models/symon-sticker/` |
| 04 | `symon-generate` | `TEXT -> IMAGE` | `C / LATER · ASAP #3` | `latent_diffusion` | [docs/symon-generate.md](symon-generate.md) | `scripts/symon_model_ops.sh symon-generate` | `/portal/models/symon-generate/` |
| 05 | `symon-restyle` | `IMAGE -> IMAGE` | `C / LATER · ASAP #4` | `latent_diffusion` | [docs/symon-restyle.md](symon-restyle.md) | `scripts/symon_model_ops.sh symon-restyle` | `/portal/models/symon-restyle/` |
| 06 | `symon-repair` | `MASKED -> IMAGE` | `C / LATER · P9` | `latent_diffusion` | [docs/symon-repair.md](symon-repair.md) | `scripts/symon_model_ops.sh symon-repair` | `/portal/models/symon-repair/` |
| 07 | `symon-read` | `IMAGE -> TEXT` | `A / FIRST · P6` | `vision_cnn` | [docs/symon-read.md](symon-read.md) | `scripts/symon_model_ops.sh symon-read` | `/portal/models/symon-read/` |
| 08 | `symon-describe` | `IMAGE -> TEXT` | `C / LATER · P10` | `multimodal_omni` | [docs/symon-describe.md](symon-describe.md) | `scripts/symon_model_ops.sh symon-describe` | `/portal/models/symon-describe/` |
| 09 | `symon-inspect` | `IMAGE -> MAP` | `B / NEXT · P7` | `vision_cnn` | [docs/symon-inspect.md](symon-inspect.md) | `scripts/symon_model_ops.sh symon-inspect` | `/portal/models/symon-inspect/` |
| 10 | `symon-compare` | `2 IMAGES -> MAP` | `B / NEXT · P8` | `vision_cnn` | [docs/symon-compare.md](symon-compare.md) | `scripts/symon_model_ops.sh symon-compare` | `/portal/models/symon-compare/` |

## MCP & API Inputs vs. Outputs
- See [mcp-architecture.md](mcp-architecture.md) for how **MCP Inputs** (`bridges/mcp-inputs/`, Symon as Client), **MCP Outputs** (`bridges/mcp-outputs/symon-mcp/`, Symon as Server), **API Inputs** (`engine/api/inputs/`), and **API Outputs** (`engine/api/outputs/`) are separated.

## Commissioning Workflow Summary
1. Follow `docs/<model>.md` and run `bash scripts/symon_model_ops.sh <model> preflight` through `commission`.
2. Watch live GPU feedback, host hardware specs, loss curves, samples, and logs in `/portal/models/<model>/` (monitoring-only WebUI).
3. Once verified, activate the model in **Administration -> Models** (`/administration/models/`).

## Platform Architecture, Network & Client Guides
- [ARCHITECTURE.md](ARCHITECTURE.md) — Current serving topology: Caddy -> Flask portal `:8000` -> FastAPI engine on a Unix socket -> `Symon 27B` in `symon-stdio` over stdin/stdout; Stripe webhook edge `:9100`; MCP gateways over `stdio`. For what is loaded right now, see [symon-27b.md §4](symon-27b.md#4-what-is-live-and-how-to-check-it).
- `docs/NETWORK-INFO.md` *(local gitignored host network guide)* — Verified WireGuard (`wg0` / TP-Link Archer BE11000 Pro) split-route fix (`pref 10151`/`10152`), Spectrum WAN gateway/ports, DNS records (`*.symoneural.com`), Caddy routes, and remote client access matrix (secrets redacted).
- [LOCAL-AI-DECISION.md](LOCAL-AI-DECISION.md) — Intermediate-level tensor/transformer engineering breakdown comparing `gpt-oss-20b` MXFP4 (`:9200`) vs `Symon-Coder-E` 2.96B PyTorch training, quantization, inherited guardrails, and parameter choices.
- Companion Native Apps & Blueprints:
  - **SymonControl (iOS)** — [`portal/app/apple/`](../portal/app/apple/) (`SymonControl.ipa`)
  - **SymonTV (Android TV & Fire TV)** — [`portal/app/android/SymonTV/`](../portal/app/android/SymonTV/) (`SymonTV.apk`)
  - **Model & Vision Roadmaps** — [`training/docs/`](../training/docs/) (`Symon_Model_Roadmap_and_Repo_Plan.pdf`, `Symon_Imager_Vision_Roadmap_and_Plan.pdf`)
  - **SYMONFLEX Provenance, Network & Local AI Package** — `docs/SYMONFLEX/` *(local gitignored provenance archive)* (`01..05` ownership/GGUF proofs, `local ai decision.{pdf,docx}`, `NetworkInfo.docx`, `SyMoNeuRaL-Network-Information-Sheet.{md,pdf}`)
