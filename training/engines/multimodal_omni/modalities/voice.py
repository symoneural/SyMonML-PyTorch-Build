"""
learn_by_interaction/modalities/voice.py — Native Local Voice I/O (STT + TTS)
=============================================================================
Provides local, privacy-preserving speech input & spoken replies with graceful
auto-detection of installed Linux/Python backends:
  - Mic recording : `arecord` (native ALSA) or Python `sounddevice` + `wave`
  - Speech-to-Text: `faster_whisper` (fast GPU/CPU) or `openai-whisper`
  - Text-to-Speech: `piper` (neural local TTS), `espeak-ng`, `espeak`, `spd-say`, or `pyttsx3`

Every recorded clip is archived under `learn_by_interaction/sessions/audio/` so
future audio-encoder / speech-token training tracks can reuse your real voice data.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path


class VoiceAdapter:
    def __init__(
        self,
        audio_dir: Path | None = None,
        piper_model: Path | None = None,
    ) -> None:
        self.audio_dir = audio_dir or (Path(__file__).resolve().parents[3] / "symon-322m-instruct/align/sessions/audio")
        self.piper_model = piper_model or self._discover_piper_model()
        self._whisper_model = None
        self._whisper_kind: str | None = None

    @staticmethod
    def _discover_piper_model() -> Path | None:
        """Locate a local Piper .onnx voice model via PIPER_VOICE_MODEL or common paths."""
        env_model = os.environ.get("PIPER_VOICE_MODEL", "").strip()
        if env_model:
            p = Path(env_model).expanduser()
            if p.is_file():
                return p
        search_dirs = [
            Path(__file__).resolve().parent / "voices",
            Path.home() / ".local/share/piper",
            Path.home() / ".local/share/piper-voices",
            Path("/usr/share/piper-voices"),
            Path("/usr/share/piper"),
        ]
        for d in search_dirs:
            if d.is_dir():
                found = sorted(d.rglob("*.onnx"))
                if found:
                    return found[0]
        return None

    @staticmethod
    def _piper_sample_rate(model_path: Path) -> int:
        """Read sample rate from <model>.onnx.json sidecar if present (default 22050 Hz)."""
        meta_path = Path(f"{model_path}.json")
        if meta_path.is_file():
            try:
                data = json.loads(meta_path.read_text(encoding="utf-8"))
                return int(data.get("audio", {}).get("sample_rate", 22050))
            except Exception:
                pass
        return 22050

    def capabilities(self) -> dict[str, str]:
        rec = "arecord" if shutil.which("arecord") else ("sounddevice" if self._has_mod("sounddevice") else "none")
        stt = (
            "faster_whisper"
            if self._has_mod("faster_whisper")
            else ("whisper" if self._has_mod("whisper") else "none")
        )
        tts = "none"
        if shutil.which("piper") and self.piper_model and self.piper_model.is_file():
            tts = f"piper ({self.piper_model.name})"
        else:
            for tool in ("piper", "espeak-ng", "espeak", "spd-say"):
                if shutil.which(tool):
                    tts = f"{tool} (needs .onnx voice)" if tool == "piper" else tool
                    break
        if tts == "none" and self._has_mod("pyttsx3"):
            tts = "pyttsx3"
        return {"record": rec, "stt": stt, "tts": tts}

    @staticmethod
    def _has_mod(name: str) -> bool:
        try:
            __import__(name)
            return True
        except ImportError:
            return False

    def record_wav(self, seconds: int = 5) -> Path | None:
        """Record a mono 16 kHz WAV clip from the default microphone."""
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        out_path = self.audio_dir / f"mic_{datetime.now().strftime('%Y%m%d_%H%M%S')}.wav"

        if shutil.which("arecord"):
            print(f"  [voice] Recording {seconds}s from microphone via arecord -> {out_path.name} ...")
            subprocess.run(
                ["arecord", "-f", "S16_LE", "-r", "16000", "-c", "1", "-d", str(seconds), str(out_path)],
                check=True,
                stderr=subprocess.DEVNULL,
            )
            return out_path

        if self._has_mod("sounddevice"):
            import wave
            import numpy as np
            import sounddevice as sd

            print(f"  [voice] Recording {seconds}s via sounddevice -> {out_path.name} ...")
            audio = sd.rec(int(seconds * 16000), samplerate=16000, channels=1, dtype="int16")
            sd.wait()
            with wave.open(str(out_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(np.asarray(audio, dtype=np.int16).tobytes())
            return out_path

        print("  [voice] No mic recorder found. Install `alsa-utils` (arecord) or `.venv/bin/python -m pip install sounddevice`.")
        return None

    def transcribe(self, audio_path: Path) -> str | None:
        """Transcribe a local audio file using faster-whisper or openai-whisper."""
        if not audio_path.exists():
            print(f"  [voice] Audio file not found: {audio_path}")
            return None

        if self._whisper_model is None:
            if self._has_mod("faster_whisper"):
                from faster_whisper import WhisperModel

                print("  [voice] Loading local faster-whisper (tiny.en, CPU int8 — keeps GPU VRAM free)...")
                self._whisper_model = WhisperModel("tiny.en", device="cpu", compute_type="int8")
                self._whisper_kind = "faster_whisper"
            elif self._has_mod("whisper"):
                import whisper

                print("  [voice] Loading local openai-whisper (tiny.en, CPU)...")
                self._whisper_model = whisper.load_model("tiny.en", device="cpu")
                self._whisper_kind = "whisper"
            else:
                print("  [voice] No local STT engine installed. Install with:")
                print("          .venv/bin/python -m pip install faster-whisper")
                return None

        if self._whisper_kind == "faster_whisper":
            segments, _ = self._whisper_model.transcribe(str(audio_path))
            return " ".join(s.text.strip() for s in segments).strip()

        res = self._whisper_model.transcribe(str(audio_path))
        return str(res.get("text", "")).strip()

    def speak(self, text: str) -> None:
        """Speak text aloud locally using Piper neural TTS or whichever native TTS engine is installed."""
        clean = text.strip()
        if not clean:
            return
        if shutil.which("piper") and self.piper_model and self.piper_model.is_file() and shutil.which("aplay"):
            sample_rate = self._piper_sample_rate(self.piper_model)
            piper_proc = subprocess.Popen(
                ["piper", "--model", str(self.piper_model), "--output-raw"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            aplay_proc = subprocess.Popen(
                ["aplay", "-q", "-r", str(sample_rate), "-f", "S16_LE", "-t", "raw", "-"],
                stdin=piper_proc.stdout,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            assert piper_proc.stdout is not None
            piper_proc.stdout.close()
            try:
                assert piper_proc.stdin is not None
                piper_proc.stdin.write((clean + "\n").encode("utf-8"))
                piper_proc.stdin.close()
            except BrokenPipeError:
                pass
            piper_proc.wait()
            aplay_proc.wait()
            return
        if shutil.which("espeak-ng"):
            subprocess.run(["espeak-ng", clean], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif shutil.which("espeak"):
            subprocess.run(["espeak", clean], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif shutil.which("spd-say"):
            subprocess.run(["spd-say", clean], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif self._has_mod("pyttsx3"):
            import pyttsx3

            eng = pyttsx3.init()
            eng.say(clean)
            eng.runAndWait()
        elif shutil.which("piper"):
            print("  [voice] `piper` is installed, but no .onnx voice model was found. Set PIPER_VOICE_MODEL=/path/to/voice.onnx.")
        else:
            print("  [voice] TTS disabled (install `piper` + voice .onnx, `espeak-ng`, or `pyttsx3`).")
