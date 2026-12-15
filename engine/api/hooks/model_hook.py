"""
engine/api/hooks/model_hook.py — Standalone PyTorch Checkpoint Loader, Hot-Swap,
SSE Token Streaming & Live Micro-Update Hook.
"""

from __future__ import annotations

import gc
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Iterator

import tiktoken

try:
    import torch
    import torch.nn.functional as F
except ImportError:
    torch = None  # type: ignore[assignment]
    F = None  # type: ignore[assignment]

from engine.api.hooks.chat_guard import (
    NATIVE_STOP_SEQUENCES,
    UNVERIFIED_TOOL_CLAIM_NOTICE,
    StreamingStopGuard,
    contains_unverified_tool_claim,
)

STACK_ROOT = Path(__file__).resolve().parents[3]
if str(STACK_ROOT) not in sys.path:
    sys.path.insert(0, str(STACK_ROOT))

if torch is not None:
    from engine.training.transformer_torch.config_322m import ModelConfig  # noqa: E402
    from engine.training.transformer_torch.transformer_322m import ModernTransformerLM  # noqa: E402
else:
    ModelConfig = None  # type: ignore[assignment,misc]
    ModernTransformerLM = None  # type: ignore[assignment,misc]


class _FallbackCpuDevice:
    """Minimal device stand-in when optional PyTorch runtime is not installed."""

    type = "cpu"

    def __str__(self) -> str:
        return "cpu"


def _no_grad_decorator(fn):
    return torch.no_grad()(fn) if torch is not None else fn


DEFAULT_TRAINING_ROOT = Path(os.environ.get("SYMON_TRAINING_ROOT", str(STACK_ROOT / "training")))
DEFAULT_CHECKPOINT = Path(
    os.environ.get(
        "SYMON_CHECKPOINT",
        str(DEFAULT_TRAINING_ROOT / "symon-322m-instruct/pretrain/checkpoints/best.pt"),
    )
)


class ModelRuntimeHook:
    """Thread-safe local GPU model manager supporting hot-swap, SSE streaming, and live teaching."""

    def __init__(self, checkpoint_path: Path | None = None, autoload: bool = True) -> None:
        self._lock = threading.RLock()
        self.device: Any = torch.device("cuda" if torch.cuda.is_available() else "cpu") if torch is not None else _FallbackCpuDevice()
        self.enc = tiktoken.get_encoding("gpt2")
        self.model: Any = None
        self.model_id: str = "unloaded"
        self.checkpoint_path: Path | None = None
        self.loaded_at: float | None = None
        self.total_live_updates: int = 0

        target = checkpoint_path or DEFAULT_CHECKPOINT
        if autoload and target.is_file():
            self.load_checkpoint(target)

    def discover_local_checkpoints(self) -> list[dict]:
        """Scan training root for available *.pt checkpoints without importing training code."""
        found: list[dict] = []
        if not DEFAULT_TRAINING_ROOT.exists():
            return found
        for p in sorted(DEFAULT_TRAINING_ROOT.rglob("*.pt")):
            if ".venv" in p.parts or ".git" in p.parts:
                continue
            rel = str(p.relative_to(DEFAULT_TRAINING_ROOT))
            label = p.parent.parent.name + "/" + p.name
            found.append(
                {
                    "id": label,
                    "path": str(p),
                    "rel_path": rel,
                    "size_mb": round(p.stat().st_size / (1024**2), 2),
                    "active": self.checkpoint_path is not None and p.resolve() == self.checkpoint_path.resolve(),
                }
            )
        return found

    def load_checkpoint(self, path: str | Path) -> dict:
        """Hot-swap active checkpoint on GPU cleanly."""
        if torch is None or ModelConfig is None or ModernTransformerLM is None:
            raise RuntimeError("PyTorch runtime (torch) is not installed in this environment.")
        ckpt_path = Path(path).expanduser()
        if not ckpt_path.is_absolute():
            ckpt_path = (DEFAULT_TRAINING_ROOT / ckpt_path).resolve()
        if not ckpt_path.is_file():
            raise FileNotFoundError(f"Checkpoint not found: {ckpt_path}")

        with self._lock:
            if self.model is not None:
                del self.model
                self.model = None
                gc.collect()
                if self.device.type == "cuda" and torch is not None:
                    torch.cuda.empty_cache()

            ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)
            if "model_config" not in ckpt or "model_state_dict" not in ckpt:
                raise ValueError(f"Unsupported checkpoint format (missing model_config/model_state_dict): {ckpt_path}")

            known_fields = {
                k: v for k, v in ckpt["model_config"].items() if k in ModelConfig.__dataclass_fields__
            }
            mcfg = ModelConfig.from_dict(known_fields)
            mcfg.use_grad_checkpoint = False
            model = ModernTransformerLM(mcfg).to(dtype=torch.bfloat16)
            state = {k.replace("._orig_mod.", "."): v for k, v in ckpt["model_state_dict"].items()}
            model.load_state_dict(state)
            self.model = model.to(self.device).eval()
            self.checkpoint_path = ckpt_path
            self.model_id = f"{ckpt_path.parent.parent.name}/{ckpt_path.name}"
            self.loaded_at = time.time()

            return self.status()

    def unload_checkpoint(self) -> dict:
        """Unload active PyTorch checkpoint from GPU VRAM (e.g., before launching heavy training)."""
        with self._lock:
            if self.model is not None:
                del self.model
                self.model = None
                gc.collect()
                if self.device.type == "cuda" and torch is not None:
                    torch.cuda.empty_cache()
            self.checkpoint_path = None
            self.model_id = "unloaded"
            self.loaded_at = None
            return self.status()

    def status(self) -> dict:
        vram_mb = (
            round(torch.cuda.memory_allocated() / (1024**2), 1)
            if (torch is not None and self.device.type == "cuda")
            else 0.0
        )
        return {
            "loaded": self.model is not None,
            "model_id": self.model_id,
            "checkpoint": str(self.checkpoint_path) if self.checkpoint_path else None,
            "device": str(self.device),
            "vram_allocated_mb": vram_mb,
            "params": self.model.num_parameters() if self.model is not None else 0,
            "total_live_updates": self.total_live_updates,
        }

    def _sample_next(
        self,
        logits: torch.Tensor,
        temperature: float,
        top_p: float,
        recent_ids: list[int] | None = None,
        repetition_penalty: float = 1.15,
    ) -> torch.Tensor:
        nl = logits[:, -1, :].clone()
        nl[:, self.enc.n_vocab :] = float("-inf")
        if recent_ids and repetition_penalty > 1.0:
            for tid in set(recent_ids[-64:]):
                if nl[0, tid] > 0:
                    nl[0, tid] /= repetition_penalty
                else:
                    nl[0, tid] *= repetition_penalty
        if temperature <= 1e-5:
            return torch.argmax(nl, dim=-1, keepdim=True)
        nl = nl / temperature
        if 0.0 < top_p < 1.0:
            s_logits, s_idx = torch.sort(nl, descending=True, dim=-1)
            cum = torch.cumsum(F.softmax(s_logits, dim=-1), dim=-1)
            rem = cum > top_p
            rem[..., 1:] = rem[..., :-1].clone()
            rem[..., 0] = False
            s_logits = s_logits.masked_fill(rem, float("-inf"))
            nl = torch.empty_like(nl).scatter_(-1, s_idx, s_logits)
        return torch.multinomial(F.softmax(nl, dim=-1), num_samples=1)

    @_no_grad_decorator
    def generate_stream(
        self,
        prompt: str,
        max_tokens: int = 160,
        temperature: float = 0.7,
        top_p: float = 0.9,
    ) -> Iterator[dict]:
        """Yield token deltas for SSE streaming, finishing with a final usage event."""
        if torch is None:
            raise RuntimeError("PyTorch runtime (torch) is not installed in this environment.")
        with self._lock:
            if self.model is None:
                raise RuntimeError("No checkpoint loaded. Call POST /api/models/load first.")

            t0 = time.perf_counter()
            ids = self.enc.encode_ordinary(prompt) or [self.enc.eot_token]
            idx = torch.tensor(
                [ids[-(self.model.cfg.context_len - 1) :]], dtype=torch.long, device=self.device
            )
            kv_caches = [None] * self.model.cfg.n_layers

            with torch.amp.autocast(device_type=self.device.type, dtype=torch.bfloat16):
                logits, _, kv_caches = self.model(idx, targets=None, kv_caches=kv_caches, start_pos=0)

            cur_pos = idx.size(1)
            out_ids: list[int] = []
            prev_decoded = ""
            emitted_parts: list[str] = []
            guard = StreamingStopGuard(NATIVE_STOP_SEQUENCES, strip_leading_space=True)
            finish_reason = "length"

            for _ in range(max_tokens):
                if cur_pos >= self.model.cfg.context_len:
                    break
                tok = self._sample_next(logits, temperature, top_p, recent_ids=out_ids, repetition_penalty=1.15)
                tid = int(tok.item())
                if tid == self.enc.eot_token:
                    finish_reason = "stop"
                    break
                out_ids.append(tid)
                full_text = self.enc.decode(out_ids)
                if not full_text.endswith("\ufffd"):
                    raw_delta = full_text[len(prev_decoded) :]
                    prev_decoded = full_text
                    if raw_delta:
                        safe = guard.feed(raw_delta)
                        if safe:
                            if contains_unverified_tool_claim("".join(emitted_parts) + safe):
                                notice = (
                                    f"\n\n{UNVERIFIED_TOOL_CLAIM_NOTICE}"
                                    if emitted_parts
                                    else UNVERIFIED_TOOL_CLAIM_NOTICE
                                )
                                emitted_parts.append(notice)
                                yield {"type": "delta", "text": notice}
                                finish_reason = "stop"
                                break
                            emitted_parts.append(safe)
                            yield {"type": "delta", "text": safe}
                        if guard.stopped:
                            finish_reason = "stop"
                            break

                with torch.amp.autocast(device_type=self.device.type, dtype=torch.bfloat16):
                    logits, _, kv_caches = self.model(tok, targets=None, kv_caches=kv_caches, start_pos=cur_pos)
                cur_pos += 1

            tail = guard.flush()
            if tail:
                emitted_parts.append(tail)
                yield {"type": "delta", "text": tail}
            if guard.stopped:
                finish_reason = "stop"

            dt = max(time.perf_counter() - t0, 1e-6)
            yield {
                "type": "done",
                "text": "".join(emitted_parts),
                "finish_reason": finish_reason,
                "prompt_tokens": len(ids),
                "completion_tokens": len(out_ids),
                "tok_per_sec": round(len(out_ids) / dt, 1),
            }

    def generate(
        self,
        prompt: str,
        max_tokens: int = 160,
        temperature: float = 0.7,
        top_p: float = 0.9,
    ) -> dict:
        final: dict = {"text": "", "prompt_tokens": 0, "completion_tokens": 0, "tok_per_sec": 0.0}
        for ev in self.generate_stream(prompt, max_tokens=max_tokens, temperature=temperature, top_p=top_p):
            if ev["type"] == "done":
                final = ev
        return final

    def live_micro_update(
        self,
        prompt: str,
        desired_response: str,
        lr: float = 2e-5,
        steps: int = 2,
    ) -> dict:
        """Apply bounded assistant-only masked BF16 AdamW micro-updates on the active model."""
        if torch is None or F is None:
            raise RuntimeError("PyTorch runtime (torch) is not installed in this environment.")
        with self._lock:
            if self.model is None:
                raise RuntimeError("No checkpoint loaded.")
            prompt_text = f"User: {prompt.strip()}\nAssistant:"
            prompt_ids = self.enc.encode_ordinary(prompt_text)
            reply_ids = self.enc.encode_ordinary(" " + desired_response.strip()) + [self.enc.eot_token]
            full_ids = (prompt_ids + reply_ids)[: self.model.cfg.context_len]
            if len(full_ids) < 4:
                raise ValueError("Teaching pair is too short (need at least 4 tokens).")

            # Assistant-only loss masking: prompt tokens = -100 so prompt probabilities stay untouched
            x_ids = full_ids[:-1]
            y_ids = full_ids[1:]
            mask_len = min(max(0, len(prompt_ids) - 1), len(y_ids) - 1)
            masked_y = [-100] * mask_len + y_ids[mask_len:]

            x = torch.tensor([x_ids], dtype=torch.long, device=self.device)
            y = torch.tensor([masked_y], dtype=torch.long, device=self.device)

            self.model.train()
            optimizer = torch.optim.AdamW(self.model.parameters(), lr=lr, weight_decay=0.01)
            loss_before = 0.0
            loss_after = 0.0
            n_steps = max(1, min(steps, 8))
            for step in range(n_steps):
                optimizer.zero_grad(set_to_none=True)
                with torch.amp.autocast(device_type=self.device.type, dtype=torch.bfloat16):
                    logits, _, _ = self.model(x, targets=None, kv_caches=None, start_pos=0)
                    loss = F.cross_entropy(logits.view(-1, logits.size(-1)), y.view(-1), ignore_index=-100)
                if step == 0:
                    loss_before = float(loss.item())
                loss.backward()
                torch.nn.utils.clip_grad_norm_(self.model.parameters(), 1.0)
                optimizer.step()
                loss_after = float(loss.item())

            self.model.eval()
            self.total_live_updates += 1
            if self.device.type == "cuda":
                torch.cuda.empty_cache()
            return {
                "updated": True,
                "assistant_masked": True,
                "steps": n_steps,
                "loss_before": round(loss_before, 4),
                "loss_after": round(loss_after, 4),
                "total_live_updates": self.total_live_updates,
            }
