# `docs/training/` — Model Architecture, Recipe & Runtime Ownership

As part of SyMoNeuRaL's layer-first reconciliation under [`AGENTS.md`](../../AGENTS.md) and [`docs/ARCHITECTURAL-COVERAGE-REGISTER.md`](../ARCHITECTURAL-COVERAGE-REGISTER.md):

- **`engine/training/`** owns canonical neural architectures, trainers, checkpoint I/O, and exporters:
  - `transformer_torch/` (canonical `config_322m.py`, `transformer_322m.py`, `train_bin.py`, `train_model_track.py`, `export_hf_and_gguf.py`, `serve_api.py`)
  - `bitnet_158/`, `hybrid_mamba/`, `vision_cnn/`, `latent_diffusion/`, `multimodal_omni/`
- **`training/`** owns declarative recipes (`symon-*/recipe.json`), datasets, checkpoints, shared portable SafeTensors cores (`training/cores/`), evaluation harnesses (`evals/`), and end-to-end validation (`test_all.py`).
- **`engine/api/hooks/model_hook.py`** and **`engine/learning/`** import canonical model definitions via `engine.training.transformer_torch`.
