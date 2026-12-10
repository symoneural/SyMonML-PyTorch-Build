# SymonStack

**Train, evaluate, and serve your own language model on Linux.** SymonStack is the self-hosted AI stack behind [SyMoNeuRaL](https://symoneural.com). It brings the whole path into one repository: turn a dataset into a checkpoint, run that checkpoint behind a streaming chat API, and connect tools without baking them into the model.

We’re building Symon in two layers: **the model**, which learns how to respond, and **the application**, which manages chat, access, and tools. That separation lets us improve our own weights while keeping the app usable with a compatible model. The development target is a single **RTX 5070 Ti (16 GB)** on Linux; it’s a reference machine, not a blanket hardware requirement.

## How it fits together

```text
Dataset → PyTorch training → checkpoint → evaluation
                               ├─→ PyTorch inference
                               └─→ HF export → GGUF when configured → llama.cpp

Browser ←→ Flask portal ←→ FastAPI ←→ selected inference backend
                              │
                          MinIO (artifacts)
MCP clients ←→ Symon bridge (separate tool interface)
```

| Component | What it does |
| --- | --- |
| [training](training/README.md) | Trains decoder-only Transformers across model recipes and engine families. FineWeb-Edu and TinyStories are 322M-parameter experiments; TinyShakespeare is a smaller learning track. The chat pipeline adds assistant-masked supervised fine-tuning (SFT), which trains on the assistant’s replies. |
| [Inference API](engine/api/app.py) and [llama.cpp runtime](engine/cpp/README.md) | Serve native PyTorch checkpoints or GGUF models through an OpenAI-compatible chat completions API. Responses stream as server-sent events (SSE). |
| [Web portal](portal/flask_app.py) and [React source](portal/web/src/App.jsx) | Flask serves the compiled Vite/React landing page and SymonChat and proxies API traffic. The landing page has a limited guest trial; the full chat and operations dashboards have separate access paths. Node is used to build the frontend, not to run Flask. |
| [MCP bridge](bridges/mcp-outputs/symon-mcp/run_mcp_http.sh) | Separate tool interface: **MCP Inputs** (`bridges/mcp-inputs/`) consume upstream connectors; **MCP Outputs** (`bridges/mcp-outputs/symon-mcp/`) expose Symon tools. |
| [Artifact storage](engine/storage/README.md) | Self-hosted MinIO stores large model files and dataset shards outside Git. The S3 API and browser console are separate endpoints. Keep them private. |

## From training run to a chat candidate

1. **Pretrain** a base model on tokenized data. The base model learns to predict text; a working endpoint alone doesn’t make it a useful chat assistant.
2. **Fine-tune for chat** from a known checkpoint. Record the source checkpoint and the training data used so the result can be reproduced and its eligibility for distribution reviewed.
3. **Evaluate and export.** Check actual answers for factual accuracy, instruction following, and continuity across turns. Export Hugging Face-compatible weights and, with the conversion tools configured, GGUF. Check that the artifact you intend to serve loads and behaves correctly in that runtime.
4. **Choose what to serve.** A good training loss, a successful export, and an unbuffered stream are different checks. None of them, by itself, is a release decision.

## Start with the part you need

- **Find your way around:** Start at [PROJECT-MAP.md](PROJECT-MAP.md) for all build, run, train, export, deploy, and test procedures, plus [PORTS.md](PORTS.md) and [training documentation](training/README.md). On a configured host, `make status` (or `bash scripts/ports.sh`) shows listener status.
- **Build the web UI:** From the repo root, with Node and pnpm installed:

  ```bash
  pnpm --dir portal/web install --frozen-lockfile
  pnpm --dir portal/web build
  ```

  These commands build the UI into `portal/web/dist/`; they don’t start a server. The Flask entry point is `portal/flask_app.py`; its [Python dependencies](portal/requirements-flask.txt) are also included in root [requirements.txt](requirements.txt). The checked-in [stack launcher](scripts/start_stack.sh) calls [portal/run_portal.sh](portal/run_portal.sh), which starts `flask_app.py` when `portal/web/dist/` and Flask are present (falling back to stdlib `server.py`, or when `PORTAL_LEGACY=1`).
- **Review deploy safety:** The [deploy script](scripts/deploy-react-flask.sh) has a `--dry-run` mode that does not write or restart, and the [preflight tests](scripts/test-preflight.sh) exercise trainer isolation using disposable processes. A web restart must not take down an active training job.

## Project status

Training, export, serving, and the web portal are in the repo. Work continues on making Symon’s own chat checkpoints more useful and verifying app integrations one at a time. The hosted app may run a different model or revision than this checkout. A production model or paid release needs its own evidence for answer quality, artifact provenance, access control, and end-to-end billing.
