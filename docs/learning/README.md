# `docs/learning/` — Continual Learning & Adaptive Capabilities

Interactive learning, live teaching, capacity adaptation, and sensor acquisition are unified into SyMoNeuRaL's authoritative root layers rather than a parallel `<initiative>/{engine,api,services,tests,docs}/` tree:

- **Engine Layer:** [`engine/learning/`](../../engine/learning/README.md) (`live_teach.py`, `capacity_monitor.py`, `modalities/{vision,voice,telemetry}.py`)
- **API Hooks & Routes:** `engine/api/hooks/teach_hook.py` & `engine/api/routes/training_and_ops.py`
- **Training Data Capture:** `training/symon-322m-instruct/align/sessions/` & `admin_alerts/hardware_advisory.jsonl`
- **Verification:** `training/test_all.py` (`test_07_live_teach_and_modalities`)
