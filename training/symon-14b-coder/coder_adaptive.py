"""Adaptive GPU memory tuner, host-RAM offloaded AdamW, and curriculum scheduler for Symon-Coder."""

from __future__ import annotations

import math
import os
import random
import subprocess
import sys
from pathlib import Path
from typing import Any

import torch
import torch.nn as nn

_ENGINE_TORCH = str(Path(__file__).resolve().parents[2] / "engine" / "training" / "transformer_torch")
if _ENGINE_TORCH not in sys.path:
    sys.path.insert(0, _ENGINE_TORCH)

from config_322m import ModelConfig
from transformer_322m import ModernTransformerLM


class CPUOffloadedAdamW:
    """
    High-throughput pinned host-RAM AdamW:
      - Keeps BF16 weights & gradients on GPU for Tensor-Core compute
      - Stages FP32 master weights, AdamW m/v moments, and a shared page-locked BF16 DMA buffer in DDR4 RAM
      - Cuts PCIe DMA traffic 2x (BF16 over the wire) with async non-blocking copies and zero per-step mallocs
    """

    def __init__(self, params: list[nn.Parameter], *, lr: float = 1e-4, weight_decay: float = 0.1) -> None:
        self.gpu_params = [p for p in params if p.requires_grad]
        self.has_cuda = any(p.device.type == "cuda" for p in self.gpu_params)
        if self.has_cuda:
            cpu_count = os.cpu_count() or 8
            torch.set_num_threads(max(4, min(10, max(1, cpu_count // 2) if cpu_count >= 12 else cpu_count)))

        self.master_params: list[nn.Parameter] = []
        self.cpu_grad_fp32: list[torch.Tensor] = []
        self.cpu_io_buf: list[torch.Tensor] = []
        decay_master: list[nn.Parameter] = []
        nodecay_master: list[nn.Parameter] = []

        for p in self.gpu_params:
            mp_t = p.detach().to(device="cpu", dtype=torch.float32)
            mp = nn.Parameter(mp_t, requires_grad=True)
            fp32_g = torch.zeros_like(mp_t, device="cpu")
            mp.grad = fp32_g
            self.master_params.append(mp)
            self.cpu_grad_fp32.append(fp32_g)
            self.cpu_io_buf.append(
                torch.empty(p.shape, device="cpu", dtype=p.dtype, pin_memory=self.has_cuda)
            )
            if p.dim() >= 2:
                decay_master.append(mp)
            else:
                nodecay_master.append(mp)

        param_groups: list[dict[str, Any]] = []
        if decay_master:
            param_groups.append({"params": decay_master, "weight_decay": weight_decay})
        if nodecay_master:
            param_groups.append({"params": nodecay_master, "weight_decay": 0.0})
        self.opt = torch.optim.AdamW(param_groups, lr=lr, betas=(0.9, 0.95))

    def zero_grad(self) -> None:
        for p in self.gpu_params:
            p.grad = None

    @property
    def param_groups(self) -> list[dict[str, Any]]:
        return self.opt.param_groups

    def state_dict(self) -> dict[str, Any]:
        return self.opt.state_dict()

    def load_state_dict(self, sd: dict[str, Any]) -> None:
        self.opt.load_state_dict(sd)

    @torch.no_grad()
    def step(self) -> float:
        active_idxs: list[int] = []
        dev: torch.device | None = None
        for idx, (gp, io_buf) in enumerate(zip(self.gpu_params, self.cpu_io_buf)):
            if gp.grad is not None:
                if dev is None and gp.device.type == "cuda":
                    dev = gp.device
                io_buf.copy_(gp.grad.detach(), non_blocking=self.has_cuda)
                active_idxs.append(idx)
        if dev is not None:
            torch.cuda.synchronize(dev)

        for idx in active_idxs:
            self.cpu_grad_fp32[idx].copy_(self.cpu_io_buf[idx])

        gnorm = float(torch.nn.utils.clip_grad_norm_(self.master_params, 1.0).item())
        self.opt.step()

        for gp, mp, io_buf in zip(self.gpu_params, self.master_params, self.cpu_io_buf):
            io_buf.copy_(mp.data)
            gp.data.copy_(io_buf, non_blocking=self.has_cuda)
        if dev is not None:
            torch.cuda.synchronize(dev)
        return gnorm


class GPUReceptiveTuner:
    """
    Dynamically tunes micro_batch, grad_accum, and activation checkpointing against
    actual measured VRAM headroom, throughput (tok/s), and GPU temperature.
    """

    def __init__(
        self,
        *,
        device: torch.device,
        initial_mb: int,
        initial_accum: int,
        ctx_len: int,
        offload_cpu: bool,
        model: ModernTransformerLM,
        max_mb: int = 10,
        target_vram_lo: float = 0.74,
        target_vram_hi: float = 0.95,
        thermal_throttle_c: int = 84,
    ) -> None:
        self.device = device
        self.mb = max(1, initial_mb)
        self.accum = max(1, initial_accum)
        self.target_seqs = max(1, self.mb * self.accum)
        self.ctx_len = ctx_len
        self.offload_cpu = offload_cpu
        self.model = model
        self.max_mb = max_mb
        self.target_vram_lo = target_vram_lo
        self.target_vram_hi = target_vram_hi
        self.thermal_throttle_c = thermal_throttle_c
        self.oom_ceiling_mb: int | None = None
        self.tps_by_mb: dict[int, float] = {}
        self.total_vram_gb = (
            torch.cuda.get_device_properties(device).total_memory / (1024**3)
            if device.type == "cuda" and torch.cuda.is_available()
            else 0.0
        )
        self._last_gpu_poll_step = -999
        self._cached_temp_c = 65
        self._cached_power_w = 0.0

    def query_thermals(self, step: int) -> tuple[int, float]:
        if self.device.type != "cuda":
            return 0, 0.0
        if step - self._last_gpu_poll_step >= 8:
            self._last_gpu_poll_step = step
            try:
                out = subprocess.check_output(
                    ["nvidia-smi", "--query-gpu=temperature.gpu,power.draw", "--format=csv,noheader,nounits"],
                    text=True,
                    timeout=1.0,
                ).strip()
                parts = [p.strip() for p in out.splitlines()[0].split(",")]
                self._cached_temp_c = int(float(parts[0]))
                self._cached_power_w = float(parts[1])
            except Exception:
                pass
        return self._cached_temp_c, self._cached_power_w

    def sync_accum(self) -> None:
        self.accum = max(1, round(self.target_seqs / max(1, self.mb)))

    def handle_oom(self) -> bool:
        """Recover from CUDA OOM by lowering micro_batch (or enabling grad_ckpt) without crashing."""
        if self.device.type == "cuda":
            torch.cuda.empty_cache()
        self.oom_ceiling_mb = max(1, self.mb)
        if self.mb > 1:
            self.mb -= 1
            self.sync_accum()
            print(
                f"[ADAPTIVE-GPU] OOM caught -> stepped down micro_batch={self.mb}, accum={self.accum}",
                flush=True,
            )
            return True
        if not self.model.cfg.use_grad_checkpoint:
            self.model.cfg.use_grad_checkpoint = True
            print("[ADAPTIVE-GPU] OOM at mb=1 -> re-enabled use_grad_checkpoint=True", flush=True)
            return True
        return False

    def adapt(self, step: int, tok_per_sec: float) -> None:
        if self.device.type != "cuda" or self.total_vram_gb <= 0:
            return
        temp_c, _power_w = self.query_thermals(step)
        alloc_gb = torch.cuda.max_memory_allocated(self.device) / (1024**3)
        reserved_gb = torch.cuda.max_memory_reserved(self.device) / (1024**3)
        ratio = alloc_gb / self.total_vram_gb
        prev_best = self.tps_by_mb.get(self.mb, 0.0)
        self.tps_by_mb[self.mb] = max(prev_best, tok_per_sec) if prev_best == 0 else (0.7 * prev_best + 0.3 * tok_per_sec)

        if ratio > self.target_vram_hi or temp_c >= self.thermal_throttle_c:
            if self.mb > 1:
                self.mb -= 1
                self.sync_accum()
                torch.cuda.empty_cache()
                torch.cuda.reset_peak_memory_stats(self.device)
                print(
                    f"[ADAPTIVE-GPU] step {step} | pressure/thermal (alloc {alloc_gb:.2f} / res {reserved_gb:.2f} / {self.total_vram_gb:.1f} GB={ratio*100:.0f}%, {temp_c}C) "
                    f"-> micro_batch={self.mb}, accum={self.accum}",
                    flush=True,
                )
            elif not self.model.cfg.use_grad_checkpoint and ratio > self.target_vram_hi:
                self.model.cfg.use_grad_checkpoint = True
                torch.cuda.empty_cache()
                torch.cuda.reset_peak_memory_stats(self.device)
                print(f"[ADAPTIVE-GPU] step {step} | enabling grad_ckpt=True (alloc {alloc_gb:.2f} GB)", flush=True)
            return

        if ratio < self.target_vram_lo and temp_c <= (self.thermal_throttle_c - 4):
            next_mb = self.mb + 1
            if next_mb <= self.max_mb and (self.oom_ceiling_mb is None or next_mb < self.oom_ceiling_mb):
                if next_mb not in self.tps_by_mb or self.tps_by_mb[next_mb] >= self.tps_by_mb[self.mb] * 0.97:
                    self.mb = next_mb
                    self.sync_accum()
                    torch.cuda.reset_peak_memory_stats(self.device)
                    print(
                        f"[ADAPTIVE-GPU] step {step} | headroom receptive (alloc {alloc_gb:.2f}/{self.total_vram_gb:.1f} GB={ratio*100:.0f}%, "
                        f"{tok_per_sec:,.0f} tok/s, {temp_c}C) -> scaling micro_batch={self.mb}, accum={self.accum}",
                        flush=True,
                    )

    def state_dict(self) -> dict[str, Any]:
        return {
            "mb": self.mb,
            "accum": self.accum,
            "oom_ceiling_mb": self.oom_ceiling_mb,
            "use_grad_checkpoint": bool(self.model.cfg.use_grad_checkpoint),
        }


class AdaptiveCurriculumScheduler:
    """
    Receptive data & optimization scheduler:
      - Warmup + WSD/Cosine LR modulated by gradient stability and loss velocity
      - Balances pretrain vs packed Code+FIM dynamically by real stream receptiveness
      - Ramps KV-cached unit-test GRPO RL frequency cleanly as code coherence emerges
    """

    def __init__(self, *, base_lr: float, total_steps: int, base_seqs: int) -> None:
        self.base_lr = float(base_lr)
        self.total_steps = max(1, int(total_steps))
        self.base_seqs = max(1, int(base_seqs))
        self.warmup_steps = max(40, min(400, int(0.03 * self.total_steps)))
        self.decay_steps = max(200, int(0.15 * self.total_steps))
        self.ema_pretrain: float | None = None
        self.ema_code: float | None = None
        self.ema_gnorm: float = 0.6
        self.last_window_loss: float | None = None
        self.plateau_windows = 0
        self.code_ratio = 0.70
        self.rl_every = 15
        self.rl_nonzero_hits = 0
        self.rl_passes = 0
        self.self_taught_pool: list[dict[str, torch.Tensor]] = []
        self.hard_code_pool: list[int] = []
        self.task_pass_ema: dict[str, float] = {}

    def update(self, stream: str, loss: float, gnorm: float) -> None:
        if stream == "pretrain":
            self.ema_pretrain = loss if self.ema_pretrain is None else (0.9 * self.ema_pretrain + 0.1 * loss)
        else:
            self.ema_code = loss if self.ema_code is None else (0.9 * self.ema_code + 0.1 * loss)
        self.ema_gnorm = 0.9 * self.ema_gnorm + 0.1 * min(gnorm, 5.0)

    def step_adaptation(self, step: int, active_loss: float) -> None:
        if step % 25 != 0:
            return
        cur = self.ema_pretrain if self.ema_pretrain is not None else active_loss
        if self.last_window_loss is not None:
            delta = self.last_window_loss - cur
            if delta < 0.008:
                self.plateau_windows += 1
            else:
                self.plateau_windows = max(0, self.plateau_windows - 1)
        self.last_window_loss = cur

        base_code = 0.65 if (self.ema_pretrain or 4.5) > 4.2 else 0.78
        if (self.ema_pretrain or 4.5) < 3.4 or (self.ema_code or 9.0) < 3.2:
            base_code = 0.85
        if self.plateau_windows >= 2:
            base_code = min(0.90, base_code + 0.05)
        self.code_ratio = base_code

        if (self.ema_code or 9.0) < 2.2 or self.rl_nonzero_hits >= 2:
            self.rl_every = 6
        elif (self.ema_code or 9.0) < 3.2 or self.rl_nonzero_hits >= 1:
            self.rl_every = 10
        else:
            self.rl_every = 20

    def pick_rl_task(self, tasks: list[dict[str, str]]) -> dict[str, str]:
        """Bias RL rollouts heavily toward unsolved/failing challenges instead of easy ones."""
        weights = [max(0.20, 1.25 - self.task_pass_ema.get(t["id"], 0.0)) for t in tasks]
        return random.choices(tasks, weights=weights, k=1)[0]

    def record_task_outcome(self, task_id: str, mean_reward: float) -> None:
        pass_signal = 1.0 if mean_reward >= 0.5 else 0.0
        prev = self.task_pass_ema.get(task_id, 0.25)
        self.task_pass_ema[task_id] = 0.7 * prev + 0.3 * pass_signal

    def update_hard_blocks(self, block_ids: list[int], batch_loss: float) -> None:
        if not block_ids:
            return
        ref = self.ema_code if self.ema_code is not None else 2.8
        if batch_loss > ref * 1.12:
            existing = set(self.hard_code_pool)
            for idx in block_ids:
                if idx >= 0 and idx not in existing:
                    self.hard_code_pool.append(idx)
                    existing.add(idx)
            if len(self.hard_code_pool) > 512:
                del self.hard_code_pool[: len(self.hard_code_pool) - 512]
        elif batch_loss < ref * 0.82 and self.hard_code_pool:
            drop = set(block_ids)
            self.hard_code_pool = [idx for idx in self.hard_code_pool if idx not in drop]

    def choose_stream(self, has_pretrain: bool, step: int, accum_idx: int) -> str:
        if not has_pretrain:
            return "code_fim"
        threshold = max(1, int(round(self.code_ratio * 10)))
        slot = (step * 7 + accum_idx * 3) % 10
        return "code_fim" if slot < threshold else "pretrain"

    def compute_lr(self, step: int, start_step: int, current_seqs: int, last_gnorm: float) -> float:
        steps_since = step - start_step
        if step <= self.warmup_steps:
            sched = self.base_lr * (step / max(1, self.warmup_steps))
        elif steps_since <= 30:
            sched = self.base_lr * (0.4 + 0.6 * (steps_since / 30.0))
        elif step >= self.total_steps - self.decay_steps:
            progress = min(1.0, max(0.0, (step - (self.total_steps - self.decay_steps)) / max(1, self.decay_steps)))
            min_lr = self.base_lr * 0.12
            sched = min_lr + 0.5 * (self.base_lr - min_lr) * (1.0 + math.cos(math.pi * progress))
        else:
            sched = self.base_lr

        batch_scale = min(1.25, math.sqrt(max(1.0, current_seqs / float(self.base_seqs))))
        plasticity = 1.0
        if last_gnorm > max(1.8, 2.5 * self.ema_gnorm):
            plasticity = 0.78
        elif self.plateau_windows >= 2 and last_gnorm < 0.75:
            plasticity = 1.10
        return sched * batch_scale * plasticity

    def state_dict(self) -> dict[str, Any]:
        return {
            "ema_pretrain": self.ema_pretrain,
            "ema_code": self.ema_code,
            "ema_gnorm": self.ema_gnorm,
            "code_ratio": self.code_ratio,
            "rl_every": self.rl_every,
            "rl_passes": self.rl_passes,
        }
