# `engine/training/multimodal_omni/`

**Status:** `PLANNED_SCAFFOLD`

Isolated runtime slot for vision-language (`symon-12b-vision`), compact grounded VLM (`symon-describe` via `vlm_describe.py`), and speech+vision Omni (`symon-7b-omni`) models.

Builds atop local modality adapters extracted into [`engine/learning/modalities/`](../../learning/modalities/README.md) (`vision.py`, `voice.py`, `telemetry.py`) while separating heavy SigLIP / audio tokenizer / Thinker-Talker dependencies from core text training.
