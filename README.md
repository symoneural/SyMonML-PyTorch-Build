# SymonTraining (`~/SymonStack/SymonTraining`)

Decoder-only Transformers built, trained, taught live via multimodal human interaction, exported to HuggingFace/GGUF, and served locally in pure PyTorch on a single **NVIDIA GeForce RTX 5070 Ti (16 GB)**.
*(GitHub repository: `symoneural/SyMonML-PyTorch-Build`, branch `main` · Large checkpoints & dataset shards synced via self-hosted MinIO S3 using `sync_artifacts.sh`.)*

## 5 Truly Standalone Work Folders + `docs/` (Zero `shared/` Coupling!)

**Every single work folder below is 100% self-contained** — you can copy, zip, or deploy **any one folder by itself** onto another machine, cloud GPU, or edge device and run it immediately with zero cross-folder dependencies. Each folder ships its own `env.sh`, `requirements.txt`, `config_322m.py`, and `transformer_322m.py` (~23 KB total):

```text
SymonTraining/
├── learn_by_docs/         # 100% standalone — Raw .txt / .md training (tiny_shakespeare, custom_docs_lora, synthetic_textbooks)
├── learn_by_bin/          # 100% standalone — High-speed uint16 .bin pretraining (tinystories_322m, fineweb_322m, long_context_322m, moe_sparse_600m)
├── learn_by_code/         # 100% standalone — Code LoRA + GRPO verifiable Python/math RL
├── learn_by_interaction/  # 100% standalone — Live human teaching (text, voice, vision, device telemetry + private sysadmin monitor + SFT & DPO)
├── deploy/                # 100% standalone — *.pt -> HuggingFace (Qwen3) & GGUF exporter + native OpenAI HTTP API server
├── docs/                  # Project-wide theory, evidence, *.pt guide, 10-track checklist, assessment & BOTH illustrated PDFs
├── sync_artifacts.sh      # Native MinIO S3 artifact sync (`push | pull | verify | list` -> local/symon-model-training)
├── test_all.py            # 10-part full standalone & end-to-end verification suite
├── Makefile               # Optional native command shortcuts (`make help`)
├── README.md
├── requirements.txt
└── .gitignore             # Ignores .venv, caches & MinIO-synced binaries (*.pt, *.bin, *.safetensors, *.gguf)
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

## Artifact Storage (Self-Hosted MinIO S3) & `.gitignore`

- **Code, scripts, configs, logs, TensorBoard runs & docs** are tracked directly in Git (`origin/main`).
- **Large model weights & binary shards (`*.pt`, `*.bin`, `*.safetensors`, `*.gguf`)** are stored in self-hosted MinIO S3 (`local/symon-model-training` on `http://127.0.0.1:9000`, Web Console `:9001`) and synced with [`sync_artifacts.sh`](sync_artifacts.sh):
  ```bash
  bash sync_artifacts.sh verify   # Byte-verify all local artifacts against MinIO
  bash sync_artifacts.sh push     # Upload local artifacts to MinIO
  bash sync_artifacts.sh pull     # Restore all artifacts from MinIO on a fresh clone
  ```
- [`.gitignore`](.gitignore) excludes `.venv/`, caches, IDE/OS metadata, and the MinIO-synced binary extensions so `git push origin main` completes in ~1 second.
