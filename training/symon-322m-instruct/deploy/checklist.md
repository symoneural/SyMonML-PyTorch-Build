# Checklist — Track 13 · Benchmark, GGUF Quantize & Local OpenAI API

Recommended Final Checkpoint: `deploy/quant_serve_322m/checkpoints/sft_322m_q4_k_m.gguf` (`~200 MB`, `> 120 tok/s`) + `eval_report.json`

- [ ] Run zero-shot baseline benchmarks (WikiText-2 ppl, HellaSwag, ARC-E, PIQA) on BF16 `best.pt`
- [ ] Export Symon SafeTensors (`SymonForCausalLM`) & verify exact logit parity (`max_abs_diff < 1e-4`)
- [ ] Quantize to `Q8_0` (`~340 MB`) and `Q4_K_M` (`~200 MB`) GGUF (`Δppl < 0.15 / 0.50`)
- [ ] Serve local OpenAI-compatible HTTP API & connect your browser UI / MCP client
