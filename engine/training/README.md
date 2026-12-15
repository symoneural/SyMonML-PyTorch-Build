# `engine/training/` — Reusable Model Architecture & Training Engines

Single authoritative home inside `engine/` for PyTorch model architectures, training/checkpoint primitives, and self-contained CPU/CUDA unit verification harnesses referenced declaratively by `training/*/recipe.json` and `training/test_all.py`. Live continual teaching, capacity monitoring, and local sensor adapters (`live_teach.py`, `capacity_monitor.py`, `modalities/`) live in [`engine/learning/`](../learning/README.md).

## Engine Inventory & Internal Responsibilities

| Engine | Core Architectures (`model`) | Training / Checkpoints (`train`) | Standalone Proofs / Modality Adapters |
| :--- | :--- | :--- | :--- |
| `transformer_torch/` | `config_322m.py`, `transformer_322m.py` (canonical 322M source of truth shared with `engine/api/hooks/model_hook.py` and `engine/learning/`) | `train_bin.py`, `train_model_track.py`, `ckpt_io.py`, `chunked_loss.py`, `prepare_shards.py`, `provenance.py` | `sample_bin.py`, `serve_api.py`, `export_hf_and_gguf.py`, `test_sanity.py` |
| `bitnet_158/` | `bitnet_model.py` (`engine.json`) | `--mode check/train` CLI | Verified in `training/test_all.py` |
| `hybrid_mamba/` | `hybrid_mamba_model.py` (`engine.json`) | `--mode check/train` CLI | Verified in `training/test_all.py` |
| `vision_cnn/` | `vision_cnn_model.py`, `vision_datasets.py` (`engine.json`) | SafeTensors core transfer + MVTec policy block | Verified in `tests/test_visual_engines.py` |
| `latent_diffusion/` | `diffusion_model.py` (`engine.json`) | Conditional diffusion UNet/VAE training | Verified in `tests/test_visual_engines.py` |
| `multimodal_omni/` | `omni_model.py`, `vlm_describe.py` (`engine.json`) | Multimodal VLM/audio tracks | Sensors extracted into `engine/learning/modalities/` (`vision.py`, `voice.py`, `telemetry.py`) |

*Rule:* Per `training/test_all.py` (`test_02`), `engine/training/` stays decoupled from `engine/api/`, `portal/`, `bridges/`, and `shared/`.
