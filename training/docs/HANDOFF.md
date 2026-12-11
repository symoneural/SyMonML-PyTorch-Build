# SymonTraining (`~/SymonStack/SymonTraining`) — External Agent & Standalone Testing Handoff

> **Purpose:** Complete project handoff so any agent or engineer operating **outside the IDE** (plain Linux terminal, SSH, standalone copied folders) has 100% of the architecture context, hardware facts, user preferences, checkpoint state, known quirks, and exact verification commands.

---

## 1. User Non-Negotiables & Working Rules (Read First!)

1. **100% Native — Zero Plugins, Zero `shared/` Folders, Zero IDE Coupling:**
   - Every work folder (`learn_by_docs/`, `learn_by_bin/`, `learn_by_code/`, `learn_by_interaction/`, `deploy/`) MUST remain **100% standalone**. You must be able to copy/zip any single folder onto another Linux machine and run it with zero cross-folder imports or external wrappers.
   - Use plain native Linux Bash + Python + PyTorch directly. Do not introduce IDE-specific plugins or black-box shortcuts.
2. **Artifact Storage Boundary (Git + Self-Hosted MinIO S3):**
   - Code, scripts, configs, logs, TensorBoard `runs/`, docs, and PDFs live in Git (`symoneural/SyMonML-PyTorch-Build`, branch `main`).
   - All large model checkpoints & binary dataset shards (`*.pt`, `*.bin`, `*.safetensors`, `*.gguf`) are stored in self-hosted MinIO S3 (`local/symon-model-training`, `http://127.0.0.1:9000` / Console `:9001`) and synced via `sync_artifacts.sh` (`push | pull | verify | list`).
   - `.gitignore` excludes `.venv/`, caches, IDE/OS files, and those MinIO-synced binary extensions so Git pushes stay instant while all 13 artifacts (16.73 GiB) remain byte-verified in MinIO.
3. **Respect Execution Boundaries:**
   - Do **not** launch multi-hour training runs without explicit user approval; provide exact commands when asked.
   - Never fabricate metrics — cite only real observed numbers from code, logs, or hardware probes.
   - Follow explicit user architectural choices directly without arguing backwards.

---

## 2. Workstation & Environment Facts

- **Repository Path:** `/home/google/SymonStack/SymonTraining` *(formerly `/home/google/SymonModelTraining` / `/home/google/projects/AGY` — all `env.sh` files auto-repair stale `.venv/bin/*` shebangs if moved again)*.
- **Primary Compute GPU:** **NVIDIA GeForce RTX 5070 Ti** (`16,303 MiB` GDDR7, `15.54 GB` PyTorch usable, CUDA `13.4` driver).
- **Secondary Display GPU:** **AMD Radeon R5 340 (`PCI:2:0:0`)**.
  - Headless compute mode script: [scripts/gpu_compute_mode.sh](../../scripts/gpu_compute_mode.sh)
  - Moves X11 + Mesa onto AMD, dropping RTX 5070 Ti idle VRAM **`1,413 MiB → 18 MiB`** (**`+1.36 GB` reclaimed**, `4–5 W` idle).
  - Commands:
    - `bash scripts/gpu_compute_mode.sh status`
    - `sudo bash scripts/gpu_compute_mode.sh compute --restart`
    - `sudo bash scripts/gpu_compute_mode.sh normal --restart` *(also TTY emergency rollback)*
- **Python Environment:** `/home/google/SymonStack/SymonTraining/.venv/bin/python` (`Python 3.13.5`, `PyTorch 2.15.0+cu132`, `Triton 3.9.0`, `numpy`, `tiktoken`, `datasets`, `tqdm`, `tensorboard`, `reportlab`, `fastapi`, `uvicorn`).
- **Detected Native Multimodal Sensors on Host:**
  - Telemetry: native Linux `/proc/*`, `/sys/class/power_supply/*`, `nvidia-smi` (0 extra deps)
  - Voice: `arecord` (mic), `piper` (local neural TTS); optional STT via `.venv/bin/python -m pip install faster-whisper`
  - Vision: `spectacle` (screen), `ffmpeg` (webcam), `PIL` (image stats); optional OCR via `sudo apt install -y tesseract-ocr`

---

## 3. Repository Structure (5 Truly Standalone Work Scopes + `docs/`)

Each of the 5 work scopes contains its own local `config_322m.py`, `transformer_322m.py`, `env.sh`, and `requirements.txt` (~23 KB), and every `.sh` script resolves its own `$SCOPE_DIR` so it works identically inside the repo OR copied completely by itself:

```text
SymonTraining/
├── README.md                  # Root overview & MinIO artifact sync guide
├── sync_artifacts.sh          # Native MinIO S3 sync (`push | pull | verify | list`)
├── test_all.py                # 10-part full standalone & end-to-end verification suite
├── Makefile                   # Optional native GNU make shortcuts (`make help`)
├── requirements.txt           # CUDA PyTorch + numpy + tiktoken + datasets + tqdm + tensorboard + reportlab
├── .gitignore                 # Ignores .venv/, caches, IDE/OS, and MinIO-synced binary extensions
│
├── learn_by_docs/             # STANDALONE — Raw .txt / .md document training
│   ├── env.sh, requirements.txt, config_322m.py, transformer_322m.py
│   ├── tiny_shakespeare/      # [Done] 10.75M char-level Transformer (train.py, sample.py, train.sh, sample.sh, data/, checkpoints/)
│   ├── custom_docs_lora/      # [Planned] <15 MB LoRA on custom .txt/.md docs (~5 GB VRAM)
│   └── synthetic_textbooks/   # [Planned] Synthetic textbook/QA distillation
│
├── learn_by_bin/              # STANDALONE — High-speed uint16 .bin shard pretraining (30.7k tok/s)
│   ├── env.sh, requirements.txt, config_322m.py, transformer_322m.py  # gpu_compute_mode.sh moved to /scripts/
│   ├── prepare_shards.py      # Rust tiktoken GPT-2 BPE -> uint16 .bin + meta.json
│   ├── train_bin.py           # BF16 + per-block torch.compile + WSD + grad accum + 14.8 GB guard
│   ├── sample_bin.py          # 0.65 GB BF16 2-phase KV-cached streaming sampler
│   ├── test_sanity.py         # 5 automated CUDA regression tests
│   ├── tinystories_322m/      # [In Progress] 474M tok shards, checkpoints/, runs/, run_smoke.sh, run_2k.sh, sample.sh
│   ├── fineweb_322m/          # [97% Done] 2.50B tok shards, checkpoints/, runs/fineweb_322m.log, run_15k/14k/10k/8k.sh, sample.sh
│   ├── long_context_322m/     # [Planned] 1k -> 4k RoPE/YaRN mid-training (--grad-ckpt)
│   └── moe_sparse_600m/       # [Planned] 8-expert Top-2 Sparse MoE (~600M total / ~220M active)
│
├── learn_by_code/             # STANDALONE — Code specialization & verifiable-logic RL
│   ├── env.sh, requirements.txt, config_322m.py, transformer_322m.py
│   ├── code_lora_322m/        # [Planned] Python/repo LoRA + Fill-in-the-Middle (FIM)
│   └── reasoning_grpo_322m/   # [Planned] GRPO Chain-of-Thought RL with deterministic Python verifier
│
├── learn_by_interaction/      # STANDALONE — Human-in-the-loop multimodal teaching
│   ├── env.sh, requirements.txt, config_322m.py, transformer_322m.py
│   ├── live_teach.py          # [Working] Live KV-cached chat + assistant-masked BF16 updates + DPO logging
│   ├── capacity_monitor.py    # [Working] Private sysadmin-only hardware/saturation advisory logger
│   ├── run_live_teach.sh      # Standalone launcher (~7.5 GB VRAM, dual-monitor safe)
│   ├── modalities/            # [Working] telemetry.py (CPU/RAM/GPU/disk/battery), voice.py (STT/TTS), vision.py (img/screen/cam/OCR)
│   ├── checkpoints/           # Live-updated best.pt (BF16) & latest.pt (FP32+AdamW)
│   ├── sessions/              # interactions.jsonl + audio/ + frames/ (auto-builds multimodal SFT/DPO dataset)
│   ├── admin_alerts/          # Private sysadmin hardware_advisory.jsonl (NEVER displayed to end user)
│   ├── sft_chat_322m/         # [Planned] Full-weight ChatML Instruction SFT
│   └── dpo_align_322m/        # [Planned] Direct Preference Optimization from human ratings
│
├── deploy/                    # STANDALONE — Export *.pt -> HF/GGUF & Local HTTP API
│   ├── env.sh, requirements.txt, config_322m.py, transformer_322m.py
│   ├── export_hf_and_gguf.py  # [Working] Maps 322M *.pt -> Symon SafeTensors (SymonForCausalLM) + optional llama.cpp GGUF
│   ├── serve_api.py           # [Working] Zero-dependency OpenAI-compatible HTTP server (/health, /v1/models, /v1/chat/completions)
│   ├── run_export.sh, run_serve.sh
│   └── quant_serve_322m/      # Export outputs, benchmarks & eval_report.json
│
└── docs/                      # Reference docs, checklists, assessment & BOTH illustrated PDFs
    ├── HANDOFF.md             # This file
    ├── theory.md, evidence.md, create.md, CHECKPOINTS_PT_GUIDE.md
    ├── ROADMAP_CHECKLIST.md, PROJECT_ASSESSMENT.md, Transformer_Visual_Reference_Guide.md
    ├── Transformer_Visual_Reference_Guide.pdf (184 KB), LLM_Roadmap_Guide.pdf (125 KB)
    └── build_visual_guide_pdf.py, build_roadmap_pdf.py
```

---

## 4. Architecture & Verified Lab State

### A. Tiny Transformer (`10.75M` · `learn_by_docs/tiny_shakespeare/`)
- **Shape:** `6L`, `D_MODEL=384`, `N_HEADS=6` (fused `self.qkv` MHA, `head_dim=64`), `CONTEXT_LEN=256`, learned `pos_emb`, 2-matrix GELU MLP (`1,536`), tied `lm_head`, `65`-char vocab (`10,745,088` params = `41.0 MB` FP32).
- **Verified:** Trained 2,500 steps compiled (`~830k–846k chars/s`, `1,602 MB` PyTorch / `2,114 MiB` `smi`). Best checkpoint **`val_loss = 1.493` at step `2,250`** (caught overfitting at `2,500`). Standalone inference uses **`96.0 MB`** peak VRAM (**17× smaller**).

### B. Modern 322M Transformer (`322,097,152` params · `config_322m.py` & `transformer_322m.py`)
- **Shape:** `24L`, `d_model=1024`, `16` Q / `4` KV heads (**4:1 GQA**, `head_dim=64`), per-head **QK-Norm** (`q_norm`, `k_norm`), half-split **RoPE** (`rope_theta=10,000.0`), **Pre-RMSNorm** (`norm1`, `norm2`, `final_norm`), **SwiGLU** (`gate_proj`, `up_proj`, `down_proj`, `d_ff=2816`), `context_len=1024`, `vocab_size=50,304` (GPT-2 BPE `50,257` padded ×128), **tied `token_emb`/`lm_head`**.
- **CRITICAL EXPORT FACT:** This architecture exports natively as **SyMoNeuRaL `SymonForCausalLM`** (`model_type: "symon"` / `general.architecture: "symon"`), supported end-to-end by our custom `llama.cpp` build and `SymonStack`!
- **Verified RTX 5070 Ti VRAM Sweep (`ctx=1024`, headless):**
  - Static FP32 state = `4.80 GB` (`1.20` weights + `1.20` grads + `2.40` AdamW `m`/`v`).
  - Each uncheckpointed 1,024-token sequence = `+0.86 GB`; gradient accumulation adds `+1.20 GB` in `train_bin.py` vs single-step preflight.
  - `mb=16 × 8 --grad-ckpt`: `~8.0 GiB` smi, `~24,438 tok/s` (`run_8k.sh`)
  - `mb=4 × 32`: `~9.8 GiB` smi, `~27,727 tok/s` (`run_10k.sh`, dual-monitor friendly)
  - `mb=8 × 16`: `14,422 MiB` smi (`13.66 GB` PyTorch), `~30,500 tok/s` (`run_14k.sh`)
  - **`mb=9 × 14` (winner):** **`15,288 MiB`** smi (**`14.51 GB`** PyTorch), **`~30,710 tok/s`** (`run_15k.sh`)
  - `mb=10`: `14.13 GB` preflight (`30,011 tok/s`) — too close to 16 GB OOM in `train_bin.py`.
- **Current Checkpoints on Disk:**
  - `learn_by_bin/tinystories_322m/`: `474.0M` train / `4.77M` val tokens (`913 MB`); 100-step smoke test caught live step-55 phase transition (`gnorm 0.44 → 3.82`, `val_loss 10.995 → 4.1787`, `ppl 65.28`). Ready for 2,000-step resume (`run_2k.sh`).
  - `learn_by_bin/fineweb_322m/`: `2.50B` train / `5.0M` val tokens (`4.78 GB`); trained steps `1 → 8,500` (`mb=8`) and `8,501 → 17,460` (`mb=9`). **`best.pt` saved at step `17,000` (`2.21B` tokens, `val_loss = 3.0979`, `ppl = 22.15`)**; `latest.pt` (`3.7 GB`) ready to finish the final `1,000` WSD cooldown steps (`17,000 → 18,000`, ~1 hr).
  - `learn_by_interaction/checkpoints/`: Initialized from `fineweb_322m/checkpoints/best.pt` (`best.pt` BF16 + `latest.pt` FP32+AdamW).
- **Inference Footprint:** `best.pt` is `712.7 MB` on SSD → **`614.5 MB`** tied BF16 VRAM → **`0.65 GB`** peak with 4:1 GQA KV-cache (**22× smaller** than training), streaming at **`52.8–54.5 BPE tok/s`**.

---

## 5. Product Vision & North Star ("Dot"-Inspired Growing Companion)

The user's long-term vision for `learn_by_interaction/` + `deploy/`:
1. **Start with a compact 100% first-party foundation** capable of running on an edge/single-GPU platform (our scratch-trained `symon-322m` base trained cleanly on commercially licensed datasets).
2. **Learn continuously from multimodal human interaction** (text, voice, vision, live user-device telemetry) — updating checkpoints live AND logging every turn (`sessions/interactions.jsonl`, `audio/`, `frames/`) for replay SFT/DPO.
3. **Autonomous Hardware & Capacity Governance (Sysadmin-Only):** As interactions accumulate and VRAM/capacity saturates, `capacity_monitor.py` **never alerts the end user** — it emits structured private advisories to `learn_by_interaction/admin_alerts/hardware_advisory.jsonl` notifying the system administrator when to expand adapters, distill into a larger parameter tier, or upgrade hardware.
4. **Ship usable models everywhere:** Export any `*.pt` checkpoint to Symon SafeTensors `SymonForCausalLM` (`.safetensors`) → native `symon` GGUF (`Q8_0` / `Q4_K_M`) or serve directly via `deploy/serve_api.py`.

---

## 6. Outside-the-IDE Verification & Test Plan (Run in Plain Terminal)

Execute these tests in a normal terminal outside the IDE to verify every standalone scope end-to-end:

### Test 1 — Core 5/5 CUDA Regression Suite (`learn_by_bin/`)
```bash
cd ~/SymonStack/SymonTraining && .venv/bin/python learn_by_bin/test_sanity.py
```
*Expect:* 5/5 `[PASS]` (tied `data_ptr`, KV-cache `2.38e-07 < 1e-4`, compile+AdamW resume `0 _orig_mod`, 4 `uint16` shards verified, `fineweb_322m/checkpoints/best.pt` smoke load at step `17000`, `val_loss=3.0979`).

### Test 2 — Native `*.pt` → Symon SafeTensors (`SymonForCausalLM`) Export (`deploy/`)
```bash
cd ~/SymonStack/SymonTraining && chmod +x deploy/run_*.sh && bash deploy/run_export.sh
```
*Expect:* Writes `deploy/quant_serve_322m/exports/fineweb_322m_hf/{config.json, generation_config.json, tokenizer_config.json, model.safetensors|pytorch_model.bin}` (`322,097,152` BF16 params mapped cleanly).
*(Optional: install `safetensors` via `.venv/bin/python -m pip install safetensors` and pass `--llama-cpp-dir /path/to/llama.cpp` to emit `Q8_0` & `Q4_K_M` GGUFs.)*

### Test 3 — Native Local OpenAI HTTP API (`deploy/serve_api.py`)
Terminal 1:
```bash
cd ~/SymonStack/SymonTraining && bash deploy/run_serve.sh --checkpoint learn_by_bin/fineweb_322m/checkpoints/best.pt --port 8000
```
Terminal 2:
```bash
curl -s http://127.0.0.1:8000/health
curl -s http://127.0.0.1:8000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"Why is the sky blue?"}],"max_tokens":60}'
```
*Expect:* `200 OK`, `~615 MB` VRAM reported by `/health`, coherent completion JSON with `tok_per_sec`.

### Test 4 — Standalone Isolation Proof (Zero Cross-Folder Dependencies!)
```bash
mkdir -p /tmp/isolated_test && cp -a ~/SymonStack/SymonTraining/learn_by_docs /tmp/isolated_test/
cd /tmp/isolated_test/learn_by_docs && bash tiny_shakespeare/sample.sh <<< "ROMEO:"
rm -rf /tmp/isolated_test
```
*(Note: pass `~/SymonStack/SymonTraining/.venv/bin/python` or let `env.sh` create a fresh local `.venv` if testing pure cold-boot isolation.)*

### Test 5 — Multimodal Live Human Teaching (`learn_by_interaction/`)
```bash
cd ~/SymonStack/SymonTraining && bash learn_by_interaction/run_live_teach.sh --telemetry
```
Test in order:
1. Ask a question → type `teach: <your preferred answer>` → verify loss drops over 3 masked gradient steps.
2. Type `/screen` → verify `spectacle` captures into `sessions/frames/` and prints `[Vision Observation: ...]`.
3. Type `/admin` → verify sysadmin advisory check works cleanly.
4. Type `save` then `quit` → verify `sessions/interactions.jsonl` recorded the turn with `telemetry` & `chosen`/`rejected` fields, and `checkpoints/{best,latest}.pt` updated.

### Test 6 — Rebuild Both Illustrated PDFs (`docs/`)
```bash
cd ~/SymonStack/SymonTraining && .venv/bin/python docs/build_visual_guide_pdf.py && .venv/bin/python docs/build_roadmap_pdf.py
```

---

## 7. Known Quirks & Priority Next Upgrades for the Next Agent

1. **Finish FineWeb-Edu Final Cooldown (`17,000 → 18,000`, ~1 hr):**
   `bash ~/SymonStack/SymonTraining/learn_by_bin/fineweb_322m/run_15k.sh` (ensure headless compute mode is active first: `bash scripts/gpu_compute_mode.sh status`).
2. **Wire `piper` TTS in `learn_by_interaction/modalities/voice.py`:**
   `VoiceAdapter.capabilities()` detects `piper` on this host, while `speak()` currently dispatches `espeak-ng`/`espeak`/`spd-say`/`pyttsx3`. Add `piper --model <voice.onnx> --output-raw | aplay -r 22050 -f S16_LE` once a Piper `.onnx` voice path is configured.
3. **Optional Multimodal Installs:**
   - Local Whisper STT: `.venv/bin/python -m pip install faster-whisper`
   - Local OCR for `/screen` & `/see`: `sudo apt install -y tesseract-ocr`
   - SafeTensors export: `.venv/bin/python -m pip install safetensors`
4. **HF Streaming Teardown Quirk (`learn_by_bin/prepare_shards.py`):**
   PyArrow background threads can exit `134` after `.bin` and `meta.json` are already flushed/closed. Always keep `prepare_shards.py` separate from `train_bin.py` and verify shards with `learn_by_bin/test_sanity.py`.
5. **High-Value Code Upgrades (see `docs/PROJECT_ASSESSMENT.md`):**
   - Add `--init-from` (load weights only, fresh AdamW & step `0`) to `learn_by_bin/train_bin.py` for Long-Context mid-training & ChatML SFT.
   - Save `torch` / `cuda` / `numpy` RNG states inside `latest.pt` for bit-exact resume reproducibility.
   - Add a 6-line `.git/hooks/pre-commit` rejecting staged files `> 50 MB` so GitHub pushes stay safe while `.gitignore` keeps all artifacts visible.
   - Verify Symon SafeTensors `SymonForCausalLM` exported weight/config parity alongside native `ModernTransformerLM` & GGUF output.
