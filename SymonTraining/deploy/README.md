# Deploy (`deploy/`) — Export `*.pt` → HuggingFace / GGUF & Serve Locally

Scope: **Turning trained `*.pt` checkpoints into portable, usable models** (HuggingFace `Qwen3ForCausalLM` `.safetensors`, quantized `GGUF` `Q8_0`/`Q4_K_M` for `llama.cpp`/`Ollama`, and a native local OpenAI-compatible HTTP API).

## Working Native Tools (Ready Right Now!)

| Tool | What It Does | Command |
| :--- | :--- | :--- |
| **[`export_hf_and_gguf.py`](export_hf_and_gguf.py)** | Maps our 322.1M `best.pt` keys directly to HuggingFace **`Qwen3ForCausalLM`** (`config.json`, `model.safetensors`, GPT-2 tokenizer config — mathematically identical to our RoPE + 4:1 GQA + QK-Norm + SwiGLU + tied weights!) and optionally invokes `llama.cpp` to produce `F16`, `Q8_0` (`~340 MB`), and `Q4_K_M` (`~200 MB`) `.gguf` files! | `.venv/bin/python deploy/export_hf_and_gguf.py` |
| **[`serve_api.py`](serve_api.py)** | Zero-dependency native PyTorch HTTP server exposing `/health`, `/v1/models`, and `/v1/chat/completions` (`~0.65 GB` BF16 VRAM) directly from any `*.pt` checkpoint! | `.venv/bin/python deploy/serve_api.py` |

## Tracks Inside `deploy/`

| Track | Status | What It Does | Recommended Final Artifact |
| :--- | :---: | :--- | :--- |
| **[`quant_serve_322m/`](quant_serve_322m/README.md)** | `[Ready to Export]` | Zero-shot benchmarks (WikiText-2, HellaSwag, ARC-E, PIQA), `.safetensors` + **GGUF** (`Q8_0` ~`340 MB`, `Q4_K_M` ~`200 MB`) export, and local OpenAI HTTP API (`> 120 tok/s` at `< 0.35 GB` VRAM!) | `deploy/quant_serve_322m/exports/gguf/*_q4_k_m.gguf` + `eval_report.json` |
