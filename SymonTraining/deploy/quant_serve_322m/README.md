# Track 13 · Benchmark, GGUF Quantize & Local OpenAI API (`deploy/quant_serve_322m/`)

Status: **`[Planned]`**

Benchmark perplexity & zero-shot accuracy, export `.safetensors` + quantized `GGUF` (`Q8_0`/`Q4_K_M`), and serve `/v1/chat/completions` locally!

- **Recommended Final Checkpoint:** `deploy/quant_serve_322m/checkpoints/sft_322m_q4_k_m.gguf` (`~200 MB`, `> 120 tok/s`) + `eval_report.json`
- **Checklist:** [`checklist.md`](checklist.md)
- **Local folders:** `data/` · `checkpoints/` · `runs/`
- **Launcher:** `bash deploy/quant_serve_322m/run.sh`
