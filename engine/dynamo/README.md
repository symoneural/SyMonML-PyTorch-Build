# `engine/dynamo/` — SymonStack NVIDIA Dynamo Runtime & GMS Adapter

Layer 4 inference runtime integration wrapping upstream **NVIDIA Dynamo** (`ai-dynamo/dynamo`,
`Apache-2.0`, pinned read-only at `/home/google/nvidia-refs/dynamo` via
`/home/google/nvidia-refs/_pins/dynamo.pin.json`).

## Architecture Mapping (RTX 5070 Ti · 15.92 GiB / 16,303 MiB)

| Symon Component | Dynamo Surface | VRAM Budget | Module |
| :--- | :--- | :--- | :--- |
| **Standalone Encoder** | `ModelInput.Text` + `ModelType.Embedding` (`/v1/embeddings`) | `1.50 GiB` (`1,536 MiB`) | [`encoder_worker.py`](encoder_worker.py) |
| **LLM Decoder** | `ModelInput.Text` + `ModelType.Chat \| Completions` (`/v1/chat/completions`) | `7.50 GiB` (`7,680 MiB`) | [`symon_worker.py`](symon_worker.py) |
| **Diffusers Decoder** | `ModelInput.Text` + `ModelType.Images` (`/v1/images/generations`) | `3.50 GiB` (`3,584 MiB`) | [`diffusers_worker.py`](diffusers_worker.py) |
| **Auxiliary / Shared Handoff / KV** | NVIDIA **GPU Memory Service (`gpu_memory_service`)** CUDA VMM (`2 MiB` granularity) | `3.42 GiB` (`3,503 MiB`) | [`vram_partitions.py`](vram_partitions.py) |
| **Tools / Router / HTTP Edge** | Compiled Rust `dynamo.frontend` (`kv-indexer`, `slot-tracker`, `select-service`, `mm-routing`, `nvtx`) | Host RAM | [`../../scripts/dynamo_stack.py`](../../scripts/dynamo_stack.py) |
| **FastAPI Boundary Adapter** | Opt-in loopback client (`SYMON_DYNAMO_BASE_URL`, default `127.0.0.1:18088`) | Host RAM | [`../api/hooks/dynamo_hook.py`](../api/hooks/dynamo_hook.py) |

## Single-Node Operation (Zero etcd / Zero NATS / Zero Production Impact)

All local single-node runs use `DYN_DISCOVERY_BACKEND=file`, `DYN_REQUEST_PLANE=tcp`, and
`DYN_EVENT_PLANE=zmq` on loopback dev ports (never touching live ports `8000`/`9100`/`9200`
or `symonstack.service`).

```bash
# Reproducible isolated build (keeps /home/google/nvidia-refs/dynamo 100% clean)
bash scripts/build_dynamo.sh

# Inspect pin, wheels, venv imports, and RTX 5070 Ti 4-partition plan
python3 scripts/dynamo_stack.py status

# Live RTX 5070 Ti CUDA VMM zero-copy GMS roundtrip proof (4 MiB, auto-freed)
/home/google/SymonBuilds/dynamo-build/.venv/bin/python scripts/dynamo_stack.py smoke-gms

# Full isolated live E2E proof (Rust Frontend + LLM + Encoder + Diffusers)
python3 scripts/dynamo_stack.py smoke-e2e
```
