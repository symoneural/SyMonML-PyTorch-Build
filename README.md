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

### 3. Defense-in-Depth Security & Zero-`.env` Credential Architecture

Typical self-hosted model/agent repos ship `.env.example` templates that push operators into keeping plaintext `.env` files next to source code, expose unauthenticated localhost TCP ports, and store mandatory password databases. **SyMoNeuRaL enforces the opposite by default:**

| Security Surface | Typical Self-Hosted Repos | SyMoNeuRaL Architecture |
| :--- | :--- | :--- |
| **Repo Secret Hygiene** | Ship `.env.example` / `.env.template` files that invite accidental plaintext `.env` commits | **Zero `.env*` templates anywhere in Git** — blocked across `.gitignore`, `.git/hooks/pre-commit`, and `tools/pre_publish_audit.py --tree` |
| **Runtime Secret Storage** | Plaintext `.env` files on disk beside application code | **Encrypted Symon Host Keyring** (`~/.config/symon/keyring.vault`, `0600`) using **RFC 8439 ChaCha20-Poly1305** + **HKDF-SHA256** bound to host `/etc/machine-id`, managed live in Owner **Administration → Settings** |
| **User Authentication** | Mandatory password tables + static OAuth secrets without PKCE | **Passwordless-first minimal storage**: W3C WebAuthn **Passkeys** (public key only), **OAuth 2.1 + RFC 7636 PKCE S256** (1-click GitHub App + Google OIDC), 15-min single-use email links, 1-click **Remove Stored Password**, plus optional **scrypt** passwords (all UTF-8 characters supported) |
| **Session & Token Storage** | Raw tokens or long-lived OAuth provider tokens kept in DB | **SHA-256 digests only** (`HttpOnly; SameSite=Lax; Secure`), immediate discard of upstream OAuth access tokens, automatic pruning of expired ephemeral states |
| **Internal IPC & Inference** | Unauthenticated TCP ports (`:8080`, `:11434`) exposed on host/LAN | Private `0600` **Unix Domain Socket** (`symon-api.sock`) + **`stdio` pipe** to native CUDA inference (`symon-stdio`, zero open inference TCP ports) |
| **Web & API Hardening** | Permissive CORS, missing CSRF checks on cookie mutations | Strict CSP, `X-Content-Type-Options: nosniff`, `Sec-Fetch-Site` + Origin CSRF guard, `Cache-Control: no-store` on `/api/auth/*` & `/api/billing/*`, per-account/IP rate limiting |

- **Model artifacts:** Restore/verify local checkpoints and `.gguf` exports via `bash training/sync_artifacts.sh pull` / `verify`.
- **Auth & integration credentials:** Configure GitHub App (1-click manifest), Google OAuth, transactional email, and Passkeys directly in **Administration → Settings** (stored encrypted inside the host-local Symon Keyring outside Git).

### 4. Verification & Deploy

```bash
.venv/bin/python -m unittest discover -s tests -p "test_*.py"
.venv/bin/python training/test_all.py
bash scripts/test-preflight.sh
bash scripts/deploy-react-flask.sh --dry-run
```

For full port, transport, and live architecture documentation, see [PORTS.md](PORTS.md), and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## SyMoNeuRaL Two-Node Bare-Metal Integration & License

- **Architecture & Runbook:** See [`ARCHITECTURE.md`](ARCHITECTURE.md) for exact As-Found -> As-Left upgrades, the two-node hardware map (**MSI `192.168.0.138`** GPU/Engine <-> **Alienware R11 `192.168.0.151:22222`** Storage/Frontend), and one-line start/stop/monitor/benchmark commands.
- **Organization Rules:** See [`AGENTS.md`](AGENTS.md) for bare-metal, zero-HTTP `stdio` data plane, and security rules across all 34 `symoneural` repositories.
- **License:** MIT License — Copyright (c) 2026 Symon SAYS LLC d/b/a Symoneural (see [`LICENSE`](LICENSE); original upstream open-source notices preserved in `THIRD_PARTY_NOTICES.md` where applicable).
