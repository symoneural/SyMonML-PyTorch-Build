# SymonModelTraining

Decoder-only Transformers built, trained, taught live via multimodal human interaction, exported to HuggingFace/GGUF, and served locally in pure PyTorch on a single **NVIDIA GeForce RTX 5070 Ti (16 GB)**.

## 5 Truly Standalone Work Folders + `docs/` (Zero `shared/` Coupling!)

**Every single work folder below is 100% self-contained** — you can copy, zip, or deploy **any one folder by itself** onto another machine, cloud GPU, or edge device and run it immediately with zero cross-folder dependencies. Each folder ships its own `env.sh`, `requirements.txt`, `config_322m.py`, and `transformer_322m.py` (~23 KB total):

```text
SymonModelTraining/
├── learn_by_docs/         # 100% standalone — Raw .txt / .md training (tiny_shakespeare, custom_docs_lora, synthetic_textbooks)
├── learn_by_bin/          # 100% standalone — High-speed uint16 .bin pretraining (tinystories_322m, fineweb_322m, long_context_322m, moe_sparse_600m)
├── learn_by_code/         # 100% standalone — Code LoRA + GRPO verifiable Python/math RL
├── learn_by_interaction/  # 100% standalone — Live human teaching (text, voice, vision, device telemetry + private sysadmin monitor + SFT & DPO)
├── deploy/                # 100% standalone — *.pt -> HuggingFace (Qwen3) & GGUF exporter + native OpenAI HTTP API server
├── docs/                  # Project-wide theory, evidence, *.pt guide, 10-track checklist, assessment & BOTH illustrated PDFs
├── Makefile               # Optional native command shortcuts (`make help`)
├── README.md
├── requirements.txt
└── .gitignore             # Keeps checkpoints, data, runs & logs visible (ignores only .venv, caches & *.pt.tmp)
```

---

## Quick Native Commands

```bash
# Run 5/5 CUDA regression tests
.venv/bin/python learn_by_bin/test_sanity.py

# Live human-in-the-loop multimodal teaching (text, voice, vision, telemetry)
.venv/bin/python -u learn_by_interaction/live_teach.py --telemetry

# Export fineweb_322m best.pt -> HuggingFace Qwen3 (.safetensors) / GGUF
.venv/bin/python deploy/export_hf_and_gguf.py

# Serve any *.pt directly as a local OpenAI HTTP API (0.65 GB VRAM)
.venv/bin/python deploy/serve_api.py

# Finish FineWeb-Edu final cooldown (17k -> 18k @ 15.3 GiB, 30.7k tok/s)
bash learn_by_bin/fineweb_322m/run_15k.sh

# Rebuild BOTH illustrated PDFs in docs/
.venv/bin/python docs/build_visual_guide_pdf.py
.venv/bin/python docs/build_roadmap_pdf.py
```

---

## Understanding `.gitignore`

[`.gitignore`](.gitignore) ignores **only** `.venv/`, Python caches (`__pycache__/`, `*.py[cod]`), IDE/OS metadata, and **`*.pt.tmp`** (in-flight crash-safe atomic checkpoint write buffers before `tmp_path.replace(path)`). **All real checkpoints (`*.pt`), datasets (`*.txt`, `*.bin`), logs (`*.log`), and TensorBoard `runs/` stay 100% visible** in your workspace. *(Stage code/docs explicitly or use Git LFS when pushing to GitHub's 100 MB per-file limit.)*
