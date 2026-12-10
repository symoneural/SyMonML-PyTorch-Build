# `training/engines/multimodal_omni/`

**Status:** `PLANNED_SCAFFOLD`

Isolated runtime slot for vision-language (`symon-12b-vision`, `google/gemma-3-12b-it` class), compact grounded VLM (`symon-describe`, `HuggingFaceTB/SmolVLM-256M-Instruct` class via `vlm_describe.py`), and speech+vision Omni (`symon-7b-omni`, `Qwen/Qwen2.5-Omni-7B` class) models.

Builds atop local modality adapters under `modalities/` (`vision.py`, `voice.py`, `telemetry.py`) while separating heavy SigLIP / audio tokenizer / Thinker-Talker dependencies from core text training.
