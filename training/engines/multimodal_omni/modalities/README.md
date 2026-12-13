# Multimodal Adapters (`training/engines/multimodal_omni/modalities/`)

Modular, local-first sensors that plug directly into [`live_teach.py`](../../transformer_torch/live_teach.py) — and archive every multimodal interaction (`audio/`, `frames/`, `telemetry`) inside `training/symon-322m-instruct/align/sessions/` so your data grows into a real multimodal training corpus!

| Adapter | File | Capabilities | Optional Installs |
| :--- | :--- | :--- | :--- |
| **Device Telemetry** | [`telemetry.py`](telemetry.py) | Live CPU load, RAM, disk, local time, desktop mode, battery, and `nvidia-smi` GPU temp/power/VRAM (**works out of the box, 0 extra packages!**) | None required |
| **Voice (STT + TTS)** | [`voice.py`](voice.py) | Mic recording (`arecord` / `sounddevice`) → local Whisper transcription (`faster-whisper` on CPU so GPU stays free) + spoken replies (`espeak-ng` / `pyttsx3`) | `.venv/bin/python -m pip install faster-whisper sounddevice` · `sudo apt install espeak-ng` |
| **Vision (Image / Screen / Cam)** | [`vision.py`](vision.py) | Image file analysis, desktop screenshots (`spectacle`/`scrot`), webcam frames (`opencv`/`ffmpeg`), brightness/resolution stats, and local `tesseract` OCR | `sudo apt install tesseract-ocr` · `.venv/bin/python -m pip install pillow opencv-python` |

## Interactive Slash Commands Inside `live_teach.py`
- `/telemetry` — toggle live device telemetry context on/off (or pass `--telemetry` at launch)
- `/voice [sec|file.wav]` — record mic audio or transcribe a local audio file into your prompt
- `/speak` — toggle spoken TTS replies on/off (or pass `--speak` at launch)
- `/see <path>` — show an image file to the model and teach it about what's inside
- `/screen` — capture your current screen (with local OCR!) and talk/teach about it
- `/cam` — capture a live webcam frame and talk/teach about it
- `/admin` — inspect private sysadmin hardware advisories (`training/symon-322m-instruct/align/admin_alerts/hardware_advisory.jsonl`)
