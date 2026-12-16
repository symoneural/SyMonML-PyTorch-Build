# SymonStack

**Train, fine-tune, benchmark, and commercially serve `Symon 27B` alongside first-party tools, visual engines, and multi-language SDKs on Linux.** SymonStack powers [SyMoNeuRaL](https://symoneural.com): unified chat, code, image & Sigil generation, Open MCP external intelligence, Stripe token billing, and sovereign PyTorch training R&D inside one clean repository.

## Architecture Overview

```text
Browser / Bearer Client (OpenAI SDKs, Python/TS/Rust/Swift)
   │  HTTPS (Caddy TLS · SSE flush_interval -1)
   ▼
Flask Portal (127.0.0.1:8000 · CSP + Security Headers + React/Vite SPA)
   │  Private Unix Domain Socket (symon-api.sock, mode 0600)
   ▼
FastAPI Engine (engine/api/app.py · Hybrid UDS + stdio)
   ├─► Native C++/CUDA LLM (`engine/cpp/build/bin/symon-stdio` over stdin/stdout, started on the first chat · `Symon 27B` `IQ4_XS` on RTX 5070 Ti 16GB)
   ├─► Visual CUDA Lease (`gpu_changer.py` · `SSD-1B` Imager & Sigils transparent cutout)
   ├─► Open MCP Gateway + `stdio` Public Intelligence (`bridges/mcp-inputs/symon-public-intel`)
   ├─► Atomic SQLite WAL Wallets & Stripe Webhook/Clawback (`billing_hook.py`)
   ├─► Auth Rate Limiting, Session Cookies & `symon_live_*` Bearer Keys (`auth_hook.py`)
   ├─► Zero-Token `/suggest` Feedback & Centralized Admin Inbox (`feedback_hook.py`)
   └─► MinIO S3 Vault & Hot SQLite Backups (`backup_hook.py`, `127.0.0.1:9000`)
```

| Zone | Responsibilities |
| :--- | :--- |
| [portal/](portal/flask_app.py) & [portal/web/](portal/web/src/App.jsx) | React 19 / Vite editorial dark UI, offline-bundled KaTeX math (`katex@0.19.1`), GFM tables, pure-React syntax highlighting, `/` Chat/Code/Sigil landing, `/symonchat/`, `/gallery/`, `/pricing/`, `/terms/`, `/privacy/`, and `/administration/`. |
| [engine/api/](engine/api/app.py) | FastAPI control & inference gateway over UDS/stdio (`symon-api.sock`), Stripe Checkout + signed HMAC webhook/refund clawback (`$9` Starter 350K / `$24` Pro 1.2M / `$59` Studio 3.5M), fair queueing, Ultra (`1.5x`) reasoning lane, `/api/feedback/*` (`/suggest`), and `/api/images/*` + `/api/sigils/*`. |
| [engine/cpp/](engine/cpp/README.md) | Native C++/CUDA inference engine (`llama.cpp` `sm_120a` + `symon_stdio.cpp`, driven over stdin/stdout, no TCP port) serving **`Symon 27B`** (`Symon-27B-IQ4_XS.gguf`, `Qwen3.8-27B` `Apache-2.0` QLoRA + IMatrix calibration) with zero unnecessary TCP loopback proxies. |
| [bridges/](bridges/sdks/README.md) | `stdio` MCP gateways (`symon-mcp` & `symon-public-intel`), plus multi-language Symon SDKs (`python`, `ts`, `rs`, `swift`, and experimental `go`/`cpp`/`wasm`). |
| [training/](training/README.md) | Model-first sovereign training (`Symon 27B` QLoRA/IMatrix pipeline, 6 model engines, 20 model family architectures, MinIO artifact sync). Large weights & checkpoints are kept outside Git via `.gitignore` and MinIO S3. |
| [tests/](tests/) & [scripts/](scripts/) | Comprehensive FastAPI/Flask/Billing/Security/Browser/MCP/SDK verification suites and safe in-place deploy (`deploy-react-flask.sh` + `rollback-react-flask.sh`). |

---

## Reproducibility & Local Setup

### 1. Python Environment

```bash
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
```

### 2. Web UI Build (`portal/web/dist/`)

With Node (`v24+`) and frontend dependencies installed:

```bash
make build-web
# or manually:
# pnpm --dir portal/web install --frozen-lockfile && (cd portal/web && node ./node_modules/vite/bin/vite.js build)
```

### 3. Model Weights & Secrets (Kept Outside Git)

- **Model artifacts:** Restore/verify local checkpoints and `.gguf` exports via `bash training/sync_artifacts.sh pull` / `verify`.
- **Stripe & runtime credentials:** Store API keys and webhook secrets outside the repo in `~/.config/symon/stripe.env` (`chmod 0600`) using `engine/api/stripe_setup.sh` as reference (`STRIPE_API_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_SCHEMA=v2`).
- **Swarms AI Agent API & Neon Postgres:** See [`.env.example`](.env.example) and [`docs/SWARMS-AGENT-INTEGRATION.md`](docs/SWARMS-AGENT-INTEGRATION.md) for `DATABASE_URL`, `OPENAI_API_KEY`, `OPENAI_MODEL`, and Antigravity IDE MCP configuration.

### 4. Verification & Deploy

```bash
.venv/bin/python -m unittest discover -s tests -p "test_*.py"
.venv/bin/python training/test_all.py
bash scripts/test-preflight.sh
bash scripts/deploy-react-flask.sh --dry-run
```

For full port, transport, and live architecture documentation, see [PORTS.md](PORTS.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), and [RELEASE-NOTES.md](RELEASE-NOTES.md).
