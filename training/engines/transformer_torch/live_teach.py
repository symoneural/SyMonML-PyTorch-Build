#!/usr/bin/env python3
"""
LearnByInteraction — Live Human-in-the-Loop Interactive Teaching Loop
=====================================================================
Talk directly to your 322M Transformer, inspect its reply, and teach it live:
  - Press [Enter] or type `good`  -> reinforces the reply & logs it
  - Type `teach: <better answer>` -> runs safe low-LR BF16 gradient steps with
                                     assistant-only loss masking (so it learns
                                     YOUR correction without overwriting general
                                     English!) AND logs a (chosen, rejected) pair
                                     for Track 12 DPO training!
  - Type `skip`                   -> move on without updating weights
  - Type `save`                   -> atomically saves updated best.pt & latest.pt
  - Type `quit`                   -> auto-saves session log + updated checkpoint

Runs cleanly in ~7.5 GB VRAM (--grad-ckpt ON), so you can run it right inside
your normal dual-monitor desktop!
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("TRITON_DEFAULT_FP_FUSION", "1")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

_SCOPE_DIR = str(Path(__file__).resolve().parent)
if _SCOPE_DIR not in sys.path:
    sys.path.insert(0, _SCOPE_DIR)
_OMNI_DIR = str(Path(__file__).resolve().parent.parent / "multimodal_omni")
if _OMNI_DIR not in sys.path:
    sys.path.insert(0, _OMNI_DIR)

import tiktoken
import torch
import torch.nn.functional as F

from capacity_monitor import SysadminCapacityMonitor
from config_322m import ModelConfig
from modalities import (
    VisionAdapter,
    VoiceAdapter,
    collect_device_telemetry,
    format_telemetry_context,
)
from transformer_322m import ModernTransformerLM


def filter_top_k_top_p(logits: torch.Tensor, top_k: int = 50, top_p: float = 0.9) -> torch.Tensor:
    if top_k > 0:
        k = min(top_k, logits.size(-1))
        cutoff = torch.topk(logits, k).values[..., -1, None]
        logits = logits.masked_fill(logits < cutoff, float("-inf"))
    if 0.0 < top_p < 1.0:
        sorted_logits, sorted_idx = torch.sort(logits, descending=True, dim=-1)
        cum_probs = torch.cumsum(F.softmax(sorted_logits, dim=-1), dim=-1)
        remove = cum_probs > top_p
        remove[..., 1:] = remove[..., :-1].clone()
        remove[..., 0] = False
        sorted_logits = sorted_logits.masked_fill(remove, float("-inf"))
        logits = torch.empty_like(logits).scatter_(-1, sorted_idx, sorted_logits)
    return logits


@torch.no_grad()
def generate_reply(
    model: ModernTransformerLM,
    enc: tiktoken.Encoding,
    prompt_text: str,
    device: torch.device,
    max_new_tokens: int = 160,
    temperature: float = 0.75,
    top_k: int = 50,
    top_p: float = 0.9,
) -> str:
    """Fast 2-phase KV-cached live generation."""
    model.eval()
    ids = enc.encode_ordinary(prompt_text) or [enc.eot_token]
    idx = torch.tensor([ids[- (model.cfg.context_len - 1) :]], dtype=torch.long, device=device)
    kv_caches = [None] * model.cfg.n_layers

    with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
        logits, _, kv_caches = model(idx, targets=None, kv_caches=kv_caches, start_pos=0)

    cur_pos = idx.size(1)
    generated_ids: list[int] = []
    printed = ""

    print("\nModel >>> ", end="", flush=True)
    for _ in range(max_new_tokens):
        if cur_pos >= model.cfg.context_len:
            break
        next_logits = logits[:, -1, :] / max(temperature, 1e-5)
        next_logits[:, enc.n_vocab :] = float("-inf")
        next_logits = filter_top_k_top_p(next_logits, top_k=top_k, top_p=top_p)
        probs = F.softmax(next_logits, dim=-1)
        next_tok = torch.multinomial(probs, num_samples=1)
        tok_id = int(next_tok.item())
        if tok_id == enc.eot_token:
            break

        generated_ids.append(tok_id)
        full_text = enc.decode(generated_ids)
        if not full_text.endswith("\ufffd"):
            delta = full_text[len(printed) :]
            if delta:
                print(delta, end="", flush=True)
                printed = full_text
        if "\nUser:" in full_text:
            break

        with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
            logits, _, kv_caches = model(next_tok, targets=None, kv_caches=kv_caches, start_pos=cur_pos)
        cur_pos += 1

    final_text = enc.decode(generated_ids)
    if len(final_text) > len(printed):
        print(final_text[len(printed) :], end="", flush=True)
    print("\n")
    return final_text.split("\nUser:")[0].strip()


def teach_step(
    model: ModernTransformerLM,
    optimizer: torch.optim.Optimizer,
    enc: tiktoken.Encoding,
    prompt_text: str,
    target_reply: str,
    device: torch.device,
    steps: int = 3,
    grad_clip: float = 1.0,
) -> tuple[float, float]:
    """
    Run `steps` assistant-only masked BF16 gradient updates so the model learns
    `target_reply` given `prompt_text` without altering prompt-token probabilities.
    Returns (loss_before, loss_after).
    """
    prompt_ids = enc.encode_ordinary(prompt_text)
    reply_ids = enc.encode_ordinary(" " + target_reply.strip()) + [enc.eot_token]
    full_ids = (prompt_ids + reply_ids)[: model.cfg.context_len]
    if len(full_ids) < 2:
        return 0.0, 0.0

    # Assistant-only loss masking: prompt tokens = -100 (ignored by cross_entropy)
    x_ids = full_ids[:-1]
    y_ids = full_ids[1:]
    prompt_len = min(len(prompt_ids), len(y_ids))
    masked_y = [-100] * max(0, prompt_len - 1) + y_ids[max(0, prompt_len - 1) :]

    x = torch.tensor([x_ids], dtype=torch.long, device=device)
    y = torch.tensor([masked_y], dtype=torch.long, device=device)

    model.train()
    losses = []
    for _ in range(steps):
        optimizer.zero_grad(set_to_none=True)
        with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
            logits, _, _ = model(x, targets=None, kv_caches=None, start_pos=0)
            loss = F.cross_entropy(logits.view(-1, logits.size(-1)), y.view(-1), ignore_index=-100)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), grad_clip)
        optimizer.step()
        losses.append(float(loss.item()))

    model.eval()
    return losses[0], losses[-1]


def save_interactive_checkpoints(
    out_dir: Path,
    model: ModernTransformerLM,
    optimizer: torch.optim.Optimizer,
    mcfg: ModelConfig,
    updates: int,
) -> None:
    """Atomically save BF16 best.pt (~713 MB) + resumable latest.pt (~3.7 GB)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    clean_sd = model.clean_state_dict()

    best_path = out_dir / "best.pt"
    best_tmp = best_path.with_suffix(".pt.tmp")
    bf16_sd = {k: v.detach().to(torch.bfloat16).cpu() for k, v in clean_sd.items()}
    torch.save(
        {
            "model_state_dict": bf16_sd,
            "model_config": mcfg.to_dict(),
            "step": updates,
            "val_loss": None,
            "tokenizer": "gpt2",
            "dtype": "bfloat16",
            "source": "training/engines/transformer_torch/live_teach.py",
        },
        best_tmp,
    )
    best_tmp.replace(best_path)

    latest_path = out_dir / "latest.pt"
    latest_tmp = latest_path.with_suffix(".pt.tmp")
    torch.save(
        {
            "model_state_dict": clean_sd,
            "optimizer_state_dict": optimizer.state_dict(),
            "model_config": mcfg.to_dict(),
            "step": updates,
            "tokenizer": "gpt2",
            "source": "training/engines/transformer_torch/live_teach.py",
        },
        latest_tmp,
    )
    latest_tmp.replace(latest_path)
    print(f"  [saved] {best_path} (BF16) & {latest_path} (FP32+AdamW) @ {updates} live updates!")


def main() -> None:
    training_root = Path(__file__).resolve().parents[2]
    m322 = training_root / "symon-322m-instruct"
    default_init = m322 / "align" / "checkpoints" / "best.pt"
    if not default_init.exists():
        sibling_fw = m322 / "pretrain" / "checkpoints" / "best.pt"
        if sibling_fw.exists():
            default_init = sibling_fw

    parser = argparse.ArgumentParser(description="Standalone Human-in-the-Loop Teaching for 322M Model")
    parser.add_argument(
        "--init-from",
        type=Path,
        default=default_init,
        help="Base checkpoint to start from if checkpoints/latest.pt does not exist yet",
    )
    parser.add_argument(
        "--checkpoint-dir",
        type=Path,
        default=scope_dir / "checkpoints",
        help="Where live-updated best.pt & latest.pt are saved",
    )
    parser.add_argument(
        "--session-log",
        type=Path,
        default=scope_dir / "sessions" / "interactions.jsonl",
        help="JSONL log of every (prompt, model_reply, human_correction) pair for future SFT/DPO",
    )
    parser.add_argument("--lr", type=float, default=2e-5, help="Gentle learning rate to prevent forgetting")
    parser.add_argument("--teach-steps", type=int, default=3, help="Gradient steps per human correction")
    parser.add_argument("--max-tokens", type=int, default=140)
    parser.add_argument("--temp", type=float, default=0.75)
    parser.add_argument("--telemetry", action="store_true", help="Attach live user-device telemetry to every turn")
    parser.add_argument("--speak", action="store_true", help="Speak model replies aloud via local TTS")
    args = parser.parse_args()

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    enc = tiktoken.get_encoding("gpt2")

    live_latest = args.checkpoint_dir / "latest.pt"
    load_path = live_latest if live_latest.exists() else args.init_from
    if not load_path.exists():
        raise FileNotFoundError(
            f"No base checkpoint found at {load_path}.\n"
            "Finish or point --init-from to a trained 322M best.pt first."
        )

    print("=" * 72)
    print("LEARN BY INTERACTION — LIVE HUMAN-IN-THE-LOOP TEACHING (322M)")
    print("=" * 72)
    print(f"Loading weights : {load_path}")
    ckpt = torch.load(load_path, map_location="cpu", weights_only=False)
    mcfg = ModelConfig.from_dict(ckpt["model_config"])
    mcfg.use_grad_checkpoint = True  # Keeps live teaching under ~7.5 GB VRAM (dual-monitor friendly!)

    model = ModernTransformerLM(mcfg).to(device)
    model.load_state_dict(ckpt["model_state_dict"])

    decay = [p for p in model.parameters() if p.dim() >= 2]
    nodecay = [p for p in model.parameters() if p.dim() < 2]
    optimizer = torch.optim.AdamW(
        [{"params": decay, "weight_decay": 0.01}, {"params": nodecay, "weight_decay": 0.0}],
        lr=args.lr,
        betas=(0.9, 0.95),
        fused=(device.type == "cuda"),
    )
    if load_path == live_latest and "optimizer_state_dict" in ckpt:
        optimizer.load_state_dict(ckpt["optimizer_state_dict"])
    updates = int(ckpt.get("step", 0)) if load_path == live_latest else 0

    args.session_log.parent.mkdir(parents=True, exist_ok=True)
    capacity_monitor = SysadminCapacityMonitor(advisory_path=scope_dir / "admin_alerts" / "hardware_advisory.jsonl")
    voice = VoiceAdapter(audio_dir=scope_dir / "sessions" / "audio")
    vision = VisionAdapter(frames_dir=scope_dir / "sessions" / "frames")
    model_params = model.num_parameters()
    use_telemetry = args.telemetry
    use_speak = args.speak

    print(f"Updates so far  : {updates} | lr={args.lr} | grad_ckpt=True (dual-monitor safe)")
    print(f"Modalities      : telemetry={'ON' if use_telemetry else 'off'} | speak={'ON' if use_speak else 'off'} | voice={voice.capabilities()} | vision={vision.capabilities()}")
    print("Slash commands  : /telemetry | /voice [sec|wav] | /speak | /see <img_path> | /screen | /cam | /admin")
    print("Feedback        : [Enter]/good = reinforce | teach: <answer> = live update | skip | save | quit\n")

    dirty = False
    while True:
        try:
            user_msg = input("You >>> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not user_msg:
            continue
        if user_msg.lower() in {"quit", "exit"}:
            break
        if user_msg.lower() == "save":
            save_interactive_checkpoints(args.checkpoint_dir, model, optimizer, mcfg, updates)
            dirty = False
            continue

        # --- Multimodal slash commands ---
        modality = "text"
        context_blocks: list[str] = []
        extra_meta: dict = {}

        if user_msg.lower() == "/telemetry":
            use_telemetry = not use_telemetry
            snap = collect_device_telemetry()
            print(f"  [telemetry] {'ENABLED' if use_telemetry else 'DISABLED'} — {format_telemetry_context(snap)}\n")
            continue
        if user_msg.lower() == "/speak":
            use_speak = not use_speak
            print(f"  [voice] Spoken TTS replies: {'ENABLED' if use_speak else 'DISABLED'}\n")
            continue
        if user_msg.lower() == "/admin":
            adv_path = capacity_monitor.advisory_path
            if adv_path.exists():
                lines = adv_path.read_text(encoding="utf-8").strip().splitlines()
                print(f"  [sysadmin] {len(lines)} advisories in {adv_path}:")
                for ln in lines[-3:]:
                    print("   ", ln)
            else:
                print(f"  [sysadmin] No hardware advisories triggered yet ({adv_path}).")
            print()
            continue

        if user_msg.lower().startswith("/voice"):
            arg = user_msg[6:].strip()
            if arg and Path(arg).exists():
                wav = Path(arg)
            else:
                secs = int(arg) if arg.isdigit() else 5
                wav = voice.record_wav(seconds=secs)
            if wav is None:
                continue
            transcript = voice.transcribe(wav)
            if not transcript:
                continue
            print(f"  [voice heard] {transcript}")
            user_msg = transcript
            modality = "voice"
            extra_meta["audio_path"] = str(wav)

        elif user_msg.lower().startswith("/see "):
            img_arg = Path(user_msg[5:].strip())
            try:
                v_info, v_block = vision.observe_image(img_arg)
                context_blocks.append(v_block)
                extra_meta["vision"] = v_info
                modality = "vision"
                print(f"  {v_block}")
                user_msg = input("Question about image >>> ").strip() or "Describe what you see."
            except Exception as exc:
                print(f"  [vision error] {exc}\n")
                continue

        elif user_msg.lower() == "/screen":
            shot = vision.capture_screen()
            if shot is None:
                continue
            v_info, v_block = vision.observe_image(shot)
            context_blocks.append(v_block)
            extra_meta["vision"] = v_info
            modality = "vision_screen"
            print(f"  {v_block}")
            user_msg = input("Question about screen >>> ").strip() or "What is on my screen?"

        elif user_msg.lower() == "/cam":
            frame = vision.capture_webcam()
            if frame is None:
                continue
            v_info, v_block = vision.observe_image(frame)
            context_blocks.append(v_block)
            extra_meta["vision"] = v_info
            modality = "vision_webcam"
            print(f"  {v_block}")
            user_msg = input("Question about camera frame >>> ").strip() or "What do you see?"

        # Attach live user-device telemetry if enabled
        tel_snapshot = collect_device_telemetry() if use_telemetry else None
        if tel_snapshot is not None:
            context_blocks.append(format_telemetry_context(tel_snapshot))
            extra_meta["telemetry"] = tel_snapshot

        prefix = ("\n".join(context_blocks) + "\n") if context_blocks else ""
        formatted_prompt = f"{prefix}User: {user_msg}\nAssistant:"
        reply = generate_reply(
            model, enc, formatted_prompt, device, max_new_tokens=args.max_tokens, temperature=args.temp
        )
        if use_speak:
            voice.speak(reply)

        try:
            fb = input("Feedback ([Enter]=good | teach: <answer> | skip | save | quit) >>> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if fb.lower() in {"quit", "exit"}:
            break
        if fb.lower() == "save":
            save_interactive_checkpoints(args.checkpoint_dir, model, optimizer, mcfg, updates)
            dirty = False
            continue
        if fb.lower() == "skip":
            continue

        record = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "modality": modality,
            "prompt": user_msg,
            "model_reply": reply,
            **extra_meta,
        }

        if fb == "" or fb.lower() == "good":
            l0, l1 = teach_step(model, optimizer, enc, formatted_prompt, reply, device, steps=1)
            updates += 1
            dirty = True
            record["action"] = "reinforce"
            record["chosen"] = reply
            print(f"  [learned] Reinforced reply (loss {l0:.3f} -> {l1:.3f} | total updates={updates})\n")
        elif fb.lower().startswith("teach:"):
            better = fb[6:].strip()
            if better:
                l0, l1 = teach_step(model, optimizer, enc, formatted_prompt, better, device, steps=args.teach_steps)
                updates += 1
                dirty = True
                record["action"] = "correct"
                record["chosen"] = better
                record["rejected"] = reply
                print(
                    f"  [taught!] Applied {args.teach_steps} masked grad steps "
                    f"(loss {l0:.3f} -> {l1:.3f} | total updates={updates})\n"
                )
        else:
            # Treat any direct typed sentence as a correction
            l0, l1 = teach_step(model, optimizer, enc, formatted_prompt, fb, device, steps=args.teach_steps)
            updates += 1
            dirty = True
            record["action"] = "correct"
            record["chosen"] = fb
            record["rejected"] = reply
            print(
                f"  [taught!] Applied {args.teach_steps} masked grad steps "
                f"(loss {l0:.3f} -> {l1:.3f} | total updates={updates})\n"
            )

        with args.session_log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

        # Silently record private sysadmin hardware/capacity advisories (never shown to end user!)
        capacity_monitor.check_and_record(
            total_updates=updates,
            model_params=model_params,
            last_loss_before=l0,
            last_loss_after=l1,
            device=device,
        )

    if dirty:
        save_interactive_checkpoints(args.checkpoint_dir, model, optimizer, mcfg, updates)
    print(f"Session log saved to {args.session_log}")


if __name__ == "__main__":
    main()
