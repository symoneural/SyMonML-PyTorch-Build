# `training/engines/multimodal_omni/`

**Status:** `PLANNED_SCAFFOLD`

Isolated runtime slot for vision-language (`symon-12b-vision`, `google/gemma-3-12b-it` class) and speech+vision Omni (`symon-7b-omni`, `Qwen/Qwen2.5-Omni-7B` class) models.

Builds atop the early modality probes in `../../learn_by_interaction/modalities/` (`vision.py`, `voice.py`, `telemetry.py`) while separating heavy SigLIP / audio tokenizer / Thinker-Talker dependencies from core text training.
