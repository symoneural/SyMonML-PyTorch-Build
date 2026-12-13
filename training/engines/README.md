# `training/engines/` — Reusable Model Architecture Engines

Single authoritative home for PyTorch architecture definitions, training/checkpoint primitives, and self-contained CPU/CUDA unit verification harnesses referenced declaratively by `training/*/recipe.json` and `training/test_all.py`.

## Engine Inventory & Internal Responsibilities

| Engine | Core Architectures (`model`) | Training / Checkpoints (`train`) | Standalone Proofs / Modality Adapters |
| :--- | :--- | :--- | :--- |
| `transformer_torch/` | `config_322m.py`, `transformer_322m.py` (canonical 322M source of truth shared with `engine/api/hooks/model_hook.py`) | `train_bin.py`, `train_model_track.py`, `ckpt_io.py`, `chunked_loss.py`, `prepare_shards.py`, `provenance.py`, `capacity_monitor.py` | `sample_bin.py`, `serve_api.py`, `live_teach.py`, `export_hf_and_gguf.py`, `test_sanity.py` |
| `bitnet_158/` | `bitnet_model.py` (`engine.json`) | `--mode check/train` CLI | Verified in `training/test_all.py` |
| `hybrid_mamba/` | `hybrid_mamba_model.py` (`engine.json`) | `--mode check/train` CLI | Verified in `training/test_all.py` |
| `vision_cnn/` | `vision_cnn_model.py`, `vision_datasets.py` (`engine.json`) | SafeTensors core transfer + MVTec policy block | Verified in `tests/test_visual_engines.py` |
| `latent_diffusion/` | `diffusion_model.py` (`engine.json`) | Conditional diffusion UNet/VAE training | Verified in `tests/test_visual_engines.py` |
| `multimodal_omni/` | `omni_model.py`, `vlm_describe.py` (`engine.json`) | Multimodal VLM/audio tracks | `modalities/{vision,voice,telemetry}.py` (isolated from `engine/` & `shared/`) |

*Rule:* Per `training/test_all.py` (`test_02`), `training/engines/` stays strictly self-contained (zero imports from `engine/`, `portal/`, `bridges/`, or `shared/`).
