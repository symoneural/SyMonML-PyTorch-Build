"""
learn_by_interaction/modalities/vision.py — Native Local Vision I/O Adapter
===========================================================================
Brings visual context (image files, desktop screenshots, and live webcam frames)
directly into `learn_by_interaction/live_teach.py` and archives every frame under
`learn_by_interaction/sessions/frames/` for future native ViT/SigLIP projector training!

Extraction pipeline (gracefully adapts to installed local tools):
  1. Image properties (resolution, aspect ratio, average brightness & color tone) via PIL/numpy
  2. Local OCR text extraction via `tesseract` (reads code, terminal errors, docs on screen!)
  3. Optional local captioning via HuggingFace BLIP/Florence if installed
"""

from __future__ import annotations

import shutil
import subprocess
from datetime import datetime
from pathlib import Path


class VisionAdapter:
    def __init__(self, frames_dir: Path | None = None) -> None:
        self.frames_dir = frames_dir or (Path(__file__).resolve().parents[3] / "symon-322m-instruct/align/sessions/frames")

    def capabilities(self) -> dict[str, str]:
        screen = "none"
        for tool in ("spectacle", "scrot", "gnome-screenshot", "import"):
            if shutil.which(tool):
                screen = tool
                break
        cam = "opencv" if self._has_mod("cv2") else ("ffmpeg" if shutil.which("ffmpeg") else "none")
        ocr = "tesseract" if shutil.which("tesseract") else "none"
        return {"screen": screen, "webcam": cam, "ocr": ocr, "pil": "yes" if self._has_mod("PIL") else "no"}

    @staticmethod
    def _has_mod(name: str) -> bool:
        try:
            __import__(name)
            return True
        except ImportError:
            return False

    def capture_screen(self) -> Path | None:
        """Capture the current desktop screen into sessions/frames/."""
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        out = self.frames_dir / f"screen_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        if shutil.which("spectacle"):
            subprocess.run(["spectacle", "-b", "-n", "-o", str(out)], check=True)
            return out
        if shutil.which("scrot"):
            subprocess.run(["scrot", str(out)], check=True)
            return out
        if shutil.which("gnome-screenshot"):
            subprocess.run(["gnome-screenshot", "-f", str(out)], check=True)
            return out
        if shutil.which("import"):
            subprocess.run(["import", "-window", "root", str(out)], check=True)
            return out
        print("  [vision] No screenshot tool found (install `spectacle`, `scrot`, or `imagemagick`).")
        return None

    def capture_webcam(self, device_index: int = 0) -> Path | None:
        """Capture one frame from the local webcam into sessions/frames/."""
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        out = self.frames_dir / f"cam_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        if self._has_mod("cv2"):
            import cv2

            cap = cv2.VideoCapture(device_index)
            ok, frame = cap.read()
            cap.release()
            if ok:
                cv2.imwrite(str(out), frame)
                return out
            print("  [vision] Could not read frame from webcam device 0.")
            return None
        if shutil.which("ffmpeg"):
            subprocess.run(
                ["ffmpeg", "-y", "-f", "v4l2", "-i", f"/dev/video{device_index}", "-frames:v", "1", str(out)],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return out if out.exists() else None
        print("  [vision] No webcam backend found (install `opencv-python` or `ffmpeg`).")
        return None

    def observe_image(self, image_path: Path, max_ocr_chars: int = 400) -> tuple[dict, str]:
        """
        Inspect an image file and produce:
          - structured observation dict (saved in interactions.jsonl)
          - compact `[Vision Observation: ...]` text block for the model prompt
        """
        if not image_path.exists():
            raise FileNotFoundError(f"Image not found: {image_path}")

        # Archive a copy into sessions/frames if it came from outside
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        if image_path.resolve().parent != self.frames_dir.resolve():
            archived = self.frames_dir / f"img_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{image_path.name}"
            shutil.copy2(image_path, archived)
        else:
            archived = image_path

        info: dict = {"image_path": str(archived), "bytes": archived.stat().st_size}
        parts = [f"file={archived.name}"]

        if self._has_mod("PIL"):
            import numpy as np
            from PIL import Image

            with Image.open(archived) as im:
                rgb = im.convert("RGB")
                w, h = rgb.size
                arr = np.asarray(rgb, dtype=np.float32)
                mean_rgb = arr.mean(axis=(0, 1))
                brightness = float(mean_rgb.mean() / 255.0)
                info["width"] = w
                info["height"] = h
                info["brightness"] = round(brightness, 2)
                info["mean_rgb"] = [round(float(c), 1) for c in mean_rgb]
                tone = "bright" if brightness > 0.65 else ("dark" if brightness < 0.30 else "medium-lit")
                parts.append(f"{w}x{h}")
                parts.append(tone)

        if shutil.which("tesseract"):
            try:
                ocr = subprocess.check_output(
                    ["tesseract", str(archived), "stdout", "--psm", "6"],
                    text=True,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                ).strip()
                if ocr:
                    snippet = " ".join(ocr.split())[:max_ocr_chars]
                    info["ocr_text"] = snippet
                    parts.append(f'visible_text="{snippet}"')
            except Exception:
                pass

        return info, "[Vision Observation: " + " | ".join(parts) + "]"
