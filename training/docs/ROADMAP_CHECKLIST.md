# Master 10-Track LLM Training Roadmap & Final-Checkpoint Checklist

> **Your single working checklist** to take **SymonModelTraining** from a 10.75M character-level Transformer all the way to a long-context, instruction-following, LoRA-adaptable, DPO-aligned, GRPO-reasoning, MoE-capable, INT4/GGUF-served local LLM — every single track engineered to fit on your **16 GB RTX 5070 Ti**.
>
> **Companion Visual Guides (PDF):**
> - [`Transformer_Visual_Reference_Guide.pdf`](Transformer_Visual_Reference_Guide.pdf) — How the Transformer internals, VRAM buckets, and live curves work
> - [`LLM_Roadmap_Guide.pdf`](LLM_Roadmap_Guide.pdf) — Illustrated architecture diagrams & VRAM budgets for all 10 tracks below
> - Deep references: [`theory.md`](theory.md) · [`evidence.md`](evidence.md) · [`CHECKPOINTS_PT_GUIDE.md`](CHECKPOINTS_PT_GUIDE.md)

---

## Dependency Flow Across All 10 Tracks

```mermaid
flowchart TD
    T1["Track 1: tiny_transformer\n10.75M Char Baseline [Done]"] --> T2["Track 2: tinystories_322m\n322M BPE Story Lab [In Progress]"]
    T2 --> T3["Track 3: fineweb_322m\n322M General Base LLM [97% Done]"]
    T3 --> T4["Track 4: long_context_322m\n1k -> 4k YaRN / RoPE Mid-Training"]
    T3 --> T5["Track 5: sft_chat_322m\nFull-Weight ChatML Instruction SFT"]
    T3 --> T6["Track 6: lora_domain_322m\nLoRA Domain Adaptation on Symon Trunk"]
    T5 --> T7["Track 7: dpo_align_322m\nDPO Preference Alignment"]
    T7 --> T8["Track 8: reasoning_grpo_322m\nVerifiable-Reward GRPO Reasoning"]
    T3 --> T9["Track 9: moe_sparse_600m\nSparse 8x Top-2 MoE Pretraining"]
    T5 --> T10["Track 10: quant_serve_322m\nINT4/GGUF Quantize, Eval & API Serve"]
    T7 --> T10
```

---

## Quick Scorecard — All 10 Tracks & Recommended Final Checkpoints

| # | Track | Architecture | Target RTX 5070 Ti VRAM | Status | Recommended Final Checkpoint / Artifact |
| :-: | :--- | :--- | :---: | :---: | :--- |
| **1** | `tiny_transformer` *(retired lab)* | `architectures/tiny_char` (`10.75M`) | `1.60 GB` (`2.11 GiB` smi) | `[Done]` | `checkpoints/tiny_transformer/best.pt` (`val_loss ≤ 1.50`) |
| **2** | `tinystories_322m` *(retired lab)* | `engine/training/transformer_torch` (`322.1M`) | `13.66 GB` (`14.4 GiB` smi) | `[In Progress]` | `checkpoints/tinystories_322m/best.pt` (`2k` steps, `val_loss ≤ 2.10`) |
| **3** | [`fineweb_322m`](../symon-322m-instruct/pretrain/README.md) | `engine/training/transformer_torch` (`322.1M`) | `14.51 GB` (`15.3 GiB` smi) | `[97% Done]` | `checkpoints/fineweb_322m/best.pt` (`18k` steps, `val_loss ≤ 3.05`) |
| **4** | `long_context_322m` *(retired lab)* | `engine/training/transformer_torch` (`4,096` ctx) | `~12.5 GB` (`--grad-ckpt`) | `[Planned]` | `checkpoints/long_context_322m/best.pt` (`4k` ctx, `ppl ≤ 24`) |
| **5** | [`sft_chat_322m`](../symon-322m-instruct/sft/checklist.md) | `engine/training/transformer_torch` (`322.1M`) | `~11–13 GB` | `[Planned]` | `checkpoints/sft_chat_322m/best.pt` (clean multi-turn ChatML) |
| **6** | [`lora_domain_322m`](../symon-14b-coder/code_lora/checklist.md) | `engine/training/transformer_torch` (`r=16`) | `~4.5–6.5 GB` | `[Planned]` | `checkpoints/lora_domain_322m/adapter_best.pt` (`< 15 MB`) + merged `best.pt` |
| **7** | [`dpo_align_322m`](../symon-322m-instruct/align/dpo/checklist.md) | `engine/training/transformer_torch` (policy+ref) | `~12–13.5 GB` (`--grad-ckpt`) | `[Planned]` | `checkpoints/dpo_align_322m/best.pt` (reward margin `> +0.5`) |
| **8** | [`reasoning_grpo_322m`](../symon-14b-think/reasoning_grpo/checklist.md) | `engine/training/transformer_torch` (RL loop) | `~11–13.5 GB` | `[Planned]` | `checkpoints/reasoning_grpo_322m/best.pt` (`+15%` math verifier pass@1) |
| **9** | [`moe_sparse_600m`](../symon-21b-a3.6b-pro/moe/checklist.md) | `engine/training/transformer_torch` (`8× Top-2`) | `~13.5–14.5 GB` (`--grad-ckpt`) | `[Planned]` | `checkpoints/moe_sparse_600m/best.pt` (balanced routing, `val_loss ≤ 2.95`) |
| **10** | [`quant_serve_322m`](../symon-322m-instruct/deploy/checklist.md) | `GGUF / INT4 / INT8` + HTTP API | `~0.25–0.65 GB` serve | `[Planned]` | `checkpoints/quant_serve_322m/sft_322m_q4_k_m.gguf` (`~200 MB`, `>120 tok/s`) |

---

## Detailed Checklists (Every Track to Final Checkpoint)

### Track 1 — `tiny_transformer` (`10.75M` Character-Level Baseline) `[Done]`
- [x] Verify CUDA GPU & 64.0 MB BF16 tensor matmul proof (`docs/common/evidence.md`)
- [x] Prepare `data/tiny_transformer/tiny_shakespeare.txt` (`1.1 MB`, `65` chars)
- [x] Run uncompiled baseline (600 steps, `~685k chars/s`, `1,639 MB` PyTorch / `2,206 MiB` `smi`)
- [x] Upgrade to `torch.compile` + fused AdamW + `DROPOUT=0.2` (2,500 steps, `~830k–846k chars/s`, `1,602 MB`)
- [x] Catch overfitting at step `2,500` and keep best checkpoint at step `2,250` (`val_loss = 1.493`)
- [x] Organize into `checkpoints/tiny_transformer/{best.pt, latest.pt}` & verify `96.0 MB` inference via `sample_tiny.py`
- [ ] *(Optional refresh)* Re-run `bash training_scripts/tiny_transformer/train_tiny_shakespeare.sh` (~30s) to populate full AdamW state in `latest.pt`

### Track 2 — `tinystories_322m` (`322.1M` Story Pretraining & Circuit Lab) `[In Progress]`
- [x] Build `data/tinystories_322m/{train.bin, val.bin, meta.json}` (`474.0M` train / `4.77M` val tokens, `913.2 MB`)
- [x] Pass 3-step VRAM preflight (`bash training_scripts/common/vram_preflight.sh 8`)
- [x] Complete 100-step smoke test (`30,565 tok/s`, caught step-55 phase transition, `val_loss 10.995 → 4.1787`, `ppl 65.28`)
- [x] Verify KV-cached BF16 inference (`0.65 GB` peak VRAM, `~52.8 tok/s`)
- [ ] Run `bash training_scripts/tinystories_322m/resume_2000.sh` (`262M` tokens, ~2.4 hrs)
- [ ] Verify final `checkpoints/tinystories_322m/best.pt` reaches **`val_loss ≤ 2.10` (`ppl ≤ 8.2`)** with coherent multi-paragraph stories

### Track 3 — `fineweb_322m` (`322.1M` General-Knowledge Base LLM) `[97% Done]`
- [x] Enable headless AMD display mode (`scripts/common/gpu-display-mode.sh compute --restart`, reclaiming `+1.36 GB`)
- [x] Stream `data/fineweb_322m/{train.bin, val.bin, meta.json}` (`2.50B` train / `5.0M` val tokens, `4.78 GB`)
- [x] Complete steps `1 → 8,500` at `mb=8 × 16` (`14.4 GiB`, `30.5k tok/s`) and upgrade to `mb=9 × 14` (`15,288 MiB`, `30.7k tok/s`)
- [x] Reach WSD cooldown milestone at step `17,000`: **`val_loss = 3.0979` (`ppl 22.15`)**, verified 5/5 in `test/common/test_sanity.py`
- [ ] Resume final 1,000 cooldown steps (`17,000 → 18,000`, ~1 hr): `bash training_scripts/fineweb_322m/train_mb9_15k.sh`
- [ ] Re-run `.venv/bin/python test/common/test_sanity.py` (5/5 PASS) and rebuild both PDFs
- [ ] **Final Recommended Base Checkpoint:** `checkpoints/fineweb_322m/best.pt` (`step 18,000`, target **`val_loss ≤ 3.05` / `ppl ≤ 21.1`**)

### Track 4 — `long_context_322m` (Mid-Training & `1k → 4k` RoPE Context Extension) `[Planned]`
- [ ] Prerequisite: Finished `checkpoints/fineweb_322m/best.pt` (step `18,000`)
- [ ] Filter/pack long FineWeb-Edu documents (`≥ 4,096` tokens) into `data/long_context_322m/{train,val}.bin` (`~300M` tokens)
- [ ] Update `ModelConfig`: `context_len=4096`, `rope_theta=100_000.0` (ABF / YaRN scaling), `use_grad_checkpoint=True`
- [ ] Run VRAM preflight at `ctx=4096` (`micro_batch=2–4`, verify `< 14.5 GB`)
- [ ] Mid-train `2,000` steps with low peak LR (`1e-4 → 2e-5` cosine) initialized from `fineweb_322m/best.pt`
- [ ] Run "Needle-in-a-Haystack" retrieval test at `1k`, `2k`, `3k`, and `4k` positions
- [ ] **Final Checkpoint:** `checkpoints/long_context_322m/best.pt` (`4,096` ctx, `val_loss ≤ 3.18` / `ppl ≤ 24`)

### Track 5 — `sft_chat_322m` (Full-Weight Supervised Chat / Instruction Fine-Tuning) `[Planned]`
- [ ] Prerequisite: Finished `checkpoints/fineweb_322m/best.pt` (or `long_context_322m/best.pt`)
- [ ] Prepare ChatML instruction dataset (`SmolTalk` / `UltraChat` / `OpenHermes` subset, `50k–100k` clean dialogues) into `data/sft_chat_322m/`
- [ ] Implement **assistant-only loss masking** (`ignore_index=-100` on user/system prompt tokens so loss trains only assistant replies!)
- [ ] Train `2–3` epochs at low LR (`2e-5 → 2e-6`, `weight_decay=0.01`, `dropout=0.05`)
- [ ] Verify `<|im_end|>` stopping, zero prompt echoing, and clean multi-turn Q&A via `sample/common/sample_322m.py`
- [ ] **Final Checkpoint:** `checkpoints/sft_chat_322m/best.pt` (clean ChatML assistant behavior)

### Track 6 — `lora_domain_322m` (`LoRA` Parameter-Efficient Domain Adaptation on Symon Trunk) `[Planned]`
- [ ] Implement `LoRALinear` (`rank=16`, `alpha=32`, `dropout=0.05`) in `architectures/adapters_lora/`
- [ ] Prepare focused domain dataset (your own code, docs, notes, or technical QA) in `data/lora_domain_322m/`
- [ ] Freeze all base weights (`requires_grad=False`), train only LoRA `(A, B)` matrices (`< 2%` params, `~4.5–6.5 GB` VRAM — fits in dual-monitor mode!)
- [ ] Verify before/after domain perplexity drop without forgetting general English
- [ ] Save `< 15 MB` `checkpoints/lora_domain_322m/adapter_best.pt` AND export merged zero-overhead `checkpoints/lora_domain_322m/best.pt`

### Track 7 — `dpo_align_322m` (Direct Preference Optimization — Alignment) `[Planned]`
- [ ] Prerequisite: Finished `checkpoints/sft_chat_322m/best.pt`
- [ ] Prepare preference pairs `(prompt, chosen, rejected)` (e.g. `UltraFeedback-binarized`, `20k–50k` pairs) in `data/dpo_align_322m/`
- [ ] Load policy (`trainable`, `--grad-ckpt`) + frozen BF16 reference model (`614.5 MB` VRAM, `@torch.no_grad()`)
- [ ] Train `1` epoch with DPO loss ($\beta = 0.1$, `lr = 5e-6`, tiny KL drift) logging `chosen_reward`, `rejected_reward`, and `reward_margin`
- [ ] Verify held-out preference accuracy `> 65%` and qualitative reduction in verbosity/hallucination
- [ ] **Final Checkpoint:** `checkpoints/dpo_align_322m/best.pt`

### Track 8 — `reasoning_grpo_322m` (Verifiable-Reward RL / GRPO Chain-of-Thought) `[Planned]`
- [ ] Prerequisite: Finished `checkpoints/sft_chat_322m/best.pt` (or `dpo_align_322m/best.pt`)
- [ ] Prepare verifiable math/logic problems (`GSM8K` / `Countdown` / synthetic arithmetic) in `data/reasoning_grpo_322m/`
- [ ] Implement deterministic reward verifier (format `<think>...</think>` + exact final answer match)
- [ ] Run Group Relative Policy Optimization (`G=4–8` rollouts/prompt, group-normalized advantage, KL penalty to reference)
- [ ] Track verifiable `pass@1` accuracy & reasoning token length curves in `runs/reasoning_grpo_322m/`
- [ ] **Final Checkpoint:** `checkpoints/reasoning_grpo_322m/best.pt` (`+15%` relative gain on held-out verifier benchmark)

### Track 9 — `moe_sparse_600m` (Sparse `8 × Top-2` Mixture-of-Experts Pretraining) `[Planned]`
- [ ] Implement `MoERouter` + `MoEBlock` (`8` experts, Top-2 active, auxiliary load-balancing loss $\alpha = 0.01$) in `architectures/modern_moe/`
- [ ] Pass 3-step VRAM preflight under `14.5 GB` (`--grad-ckpt`, `micro_batch=4`)
- [ ] Verify zero router collapse (all 8 experts stay between `8%–18%` token load) in TensorBoard `runs/moe_sparse_600m/`
- [ ] Pretrain on `data/fineweb_322m/` (`2.50B` tokens) and compare loss-per-FLOP vs dense `fineweb_322m`
- [ ] **Final Checkpoint:** `checkpoints/moe_sparse_600m/best.pt` (`val_loss ≤ 2.95`, balanced routing)

### Track 10 — `quant_serve_322m` (Quantization `INT8`/`INT4`/`GGUF`, Evals & Local API Server) `[Planned]`
- [ ] Run standardized zero-shot benchmarks (WikiText-2 ppl, HellaSwag, ARC-Easy, PIQA) on BF16 `best.pt` baseline
- [ ] Export BF16 weights to HuggingFace `.safetensors` + convert to quantized **GGUF** (`Q8_0` ~`340 MB`, `Q4_K_M` ~`200 MB`)
- [ ] Measure quality retention (`Δppl < 0.15` for `Q8_0`, `< 0.5` for `Q4_K_M`) and decode speedup (`> 120 tok/s`)
- [ ] Launch local OpenAI-compatible HTTP server (`llama-server` / `vLLM` / FastAPI) proving the exact `UI → HTTP → Server → VRAM` diagram from [`theory.md`](theory.md)!
- [ ] **Final Artifacts:** `checkpoints/quant_serve_322m/{sft_322m_q8_0.gguf, sft_322m_q4_k_m.gguf, eval_report.json}`
