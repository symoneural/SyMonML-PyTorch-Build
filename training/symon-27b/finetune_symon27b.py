#!/usr/bin/env python3
"""
training/symon-27b/finetune_symon27b.py
Commercial 4-bit NF4 QLoRA SFT -> CPU BF16 Merge -> llama.cpp GGUF -> IMatrix -> IQ4_XS Rebrand
for Symon 27B (derived from Apache-2.0 Qwen/Qwen3.8-27B).
"""

from __future__ import annotations

import argparse
import gc
import json
import math
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from shared.storage.artifact_guard import (  # noqa: E402
    DEFAULT_PROTECTED_ROOTS,
    ArtifactOutputGuardError,
    safe_publish_isolated_artifact,
    validate_isolated_model_output,
)

BASE_HF_DIR = Path("/home/google/.cache/qwen38-27b-hf")
DATA_PATH = Path("/home/google/SymonStack/training/symon-27b/data/symon_27b_sft.jsonl")
OUT_ROOT = Path("/home/google/SymonStack/training/symon-27b")
LORA_DIR = OUT_ROOT / "checkpoints" / "symon_27b_lora"
MERGED_HF_DIR = OUT_ROOT / "exports" / "Symon-27B-HF"
IMATRIX_PATH = OUT_ROOT / "exports" / "symon_27b.imatrix"
PRODUCTION_SERVING_GGUF_FORBIDDEN = Path("/home/google/.cache/symon-preview-models/Symon-27B-IQ4_XS.gguf")
TMP_BF16_GGUF = OUT_ROOT / "exports" / "symon-27b-bf16.gguf"

LLAMA_CONVERT = Path("/home/google/SymonStack/engine/cpp/src/llama.cpp/convert_hf_to_gguf.py")
LLAMA_IMATRIX = Path("/home/google/SymonStack/engine/cpp/build/bin/llama-imatrix")
LLAMA_QUANTIZE = Path("/home/google/SymonStack/engine/cpp/build/bin/llama-quantize")
LLAMA_LIB = "/home/google/SymonStack/engine/cpp/build/bin"


def resolve_isolated_target_gguf(
    output_gguf: str | Path | None,
    *,
    output_dir: str | Path | None = None,
    allow_existing_overwrite: bool = False,
) -> Path:
    """Resolve and strictly validate an isolated GGUF output path (NEVER live production cache)."""
    if output_gguf:
        candidate = Path(output_gguf)
    elif output_dir:
        candidate = Path(output_dir) / "Symon-27B-IQ4_XS.candidate.gguf"
    else:
        raise ArtifactOutputGuardError(
            "Explicit --output-dir or --output-gguf is required; writing directly to "
            f"production serving cache ({PRODUCTION_SERVING_GGUF_FORBIDDEN}) is forbidden."
        )
    return validate_isolated_model_output(
        candidate,
        protected_roots=DEFAULT_PROTECTED_ROOTS,
        protected_serving_aliases=(PRODUCTION_SERVING_GGUF_FORBIDDEN,),
        allow_existing_overwrite=allow_existing_overwrite,
    )


def _import_training_stack():
    import torch
    from accelerate.hooks import remove_hook_from_module
    from peft import LoraConfig, PeftModel, get_peft_model, load_peft_weights, set_peft_model_state_dict
    from transformers import AutoTokenizer, BitsAndBytesConfig, Qwen3_5ForConditionalGeneration

    return (
        torch,
        remove_hook_from_module,
        LoraConfig,
        PeftModel,
        get_peft_model,
        load_peft_weights,
        set_peft_model_state_dict,
        AutoTokenizer,
        BitsAndBytesConfig,
        Qwen3_5ForConditionalGeneration,
    )


def encode_sft_rows(tokenizer, rows_path: Path, max_seq_len: int) -> list[tuple]:
    import torch

    samples: list[tuple] = []
    raw_lines = rows_path.read_text(encoding="utf-8").splitlines()
    for line in raw_lines:
        if not line.strip():
            continue
        obj = json.loads(line)
        msgs = obj.get("messages") or []
        if len(msgs) < 2 or msgs[-1].get("role") != "assistant":
            continue
        prompt_text = tokenizer.apply_chat_template(
            msgs[:-1], tokenize=False, add_generation_prompt=True
        )
        full_text = tokenizer.apply_chat_template(
            msgs, tokenize=False, add_generation_prompt=False
        )
        p_ids = tokenizer(prompt_text, add_special_tokens=False)["input_ids"]
        f_ids = tokenizer(full_text, add_special_tokens=False)["input_ids"]
        if len(f_ids) > max_seq_len:
            f_ids = f_ids[:max_seq_len]
        if len(f_ids) <= len(p_ids) + 4:
            continue
        labels = [-100] * min(len(p_ids), len(f_ids)) + f_ids[min(len(p_ids), len(f_ids)) :]
        if all(x == -100 for x in labels):
            continue
        samples.append(
            (
                torch.tensor(f_ids, dtype=torch.long),
                torch.tensor(labels, dtype=torch.long),
            )
        )
    return samples


def train_qlora(args) -> dict:
    (
        torch,
        remove_hook_from_module,
        LoraConfig,
        PeftModel,
        get_peft_model,
        load_peft_weights,
        set_peft_model_state_dict,
        AutoTokenizer,
        BitsAndBytesConfig,
        Qwen3_5ForConditionalGeneration,
    ) = _import_training_stack()
    run_dir = OUT_ROOT / "runs" / "latest"
    run_dir.mkdir(parents=True, exist_ok=True)
    log_fp = (run_dir / "training.log").open("w", encoding="utf-8")

    def log(msg: str) -> None:
        print(msg, flush=True)
        log_fp.write(msg + "\n")
        log_fp.flush()

    log(f"SYMON 27B QLORA SFT | base={BASE_HF_DIR} | data={DATA_PATH}")
    torch.set_num_threads(16)
    tokenizer = AutoTokenizer.from_pretrained(str(BASE_HF_DIR), trust_remote_code=False)
    samples = encode_sft_rows(tokenizer, DATA_PATH, args.max_seq_len)
    log(f"Encoded {len(samples)} assistant-masked sequences (max_seq_len={args.max_seq_len})")

    bnb_cfg = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16,
        bnb_4bit_use_double_quant=True,
        llm_int8_enable_fp32_cpu_offload=True,
        llm_int8_skip_modules=[
            "model.visual",
            "mtp",
            "lm_head",
            "model.language_model.embed_tokens",
        ],
    )
    # Place all 64 quantized decoder layers (12.7 GiB NF4) on cuda:0; keep
    # unquantized 2.37 GiB embed_tokens + 2.37 GiB lm_head + visual/mtp on CPU RAM.
    device_map = {
        "model.visual": "cpu",
        "mtp": "cpu",
        "model.language_model.embed_tokens": "cpu",
        "model.language_model.norm": 0,
        "model.language_model.rotary_emb": 0,
        "lm_head": "cpu",
    }
    for layer_i in range(64):
        device_map[f"model.language_model.layers.{layer_i}"] = 0

    model = Qwen3_5ForConditionalGeneration.from_pretrained(
        str(BASE_HF_DIR),
        quantization_config=bnb_cfg,
        device_map=device_map,
        torch_dtype=torch.bfloat16,
    )
    model.config.use_cache = False
    for p in model.parameters():
        p.requires_grad_(False)

    # Execute 2.37 GiB embed_tokens & 2.37 GiB lm_head cleanly on CPU RAM without
    # Accelerate attempting to preload them onto cuda:0; autograd passes tiny
    # [B, L, 5120] hidden activations seamlessly across devices.
    emb = model.model.language_model.embed_tokens
    remove_hook_from_module(emb, recurse=True)
    emb.to("cpu", dtype=torch.bfloat16)
    _orig_emb_fwd = emb.forward
    emb.forward = lambda ids: _orig_emb_fwd(ids.to("cpu")).to("cuda:0")

    lmh = model.lm_head
    remove_hook_from_module(lmh, recurse=True)
    # Keep CPU lm_head in float32 if host lacks AVX-512 BF16 (10900KF has AVX2 FP32)
    lmh.to("cpu", dtype=torch.float32)

    # Avoid unnecessary visual/mtp onloading while training text backbone
    remove_hook_from_module(model.model.visual, recurse=True)
    if hasattr(model, "mtp"):
        remove_hook_from_module(model.mtp, recurse=True)

    model.gradient_checkpointing_enable()
    model.enable_input_require_grads()

    lora_cfg = LoraConfig(
        r=args.lora_r,
        lora_alpha=args.lora_alpha,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=[
            "q_proj",
            "k_proj",
            "v_proj",
            "o_proj",
            "gate_proj",
            "up_proj",
            "down_proj",
            "in_proj_qkv",
            "in_proj_z",
            "out_proj",
        ],
        exclude_modules=".*(?:visual|mtp).*",
    )
    model = get_peft_model(model, lora_cfg)
    if args.resume_lora and (LORA_DIR / "adapter_model.safetensors").is_file():
        log(f"Loading existing LoRA adapter weights directly onto cuda:0 from {LORA_DIR}")
        adapters = load_peft_weights(str(LORA_DIR), device="cuda:0")
        set_peft_model_state_dict(model, adapters)
    model.print_trainable_parameters()

    # Access inner language_model backbone so we only project valid shifted answer tokens
    # through CPU BF16 lm_head (4x-6x faster than projecting padded/prompt positions!).
    text_backbone = model.base_model.model.model.language_model
    lm_weight = lmh.weight

    trainable = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(trainable, lr=args.lr, weight_decay=0.01)

    total_micro = len(samples) * args.epochs
    total_opt_steps = max(1, math.ceil(total_micro / args.grad_accum))
    if args.max_steps > 0:
        total_opt_steps = min(total_opt_steps, args.max_steps)

    log(
        f"Training config: epochs={args.epochs}, grad_accum={args.grad_accum}, "
        f"total_opt_steps={total_opt_steps}, lr={args.lr}, r={args.lora_r}"
    )

    model.train()
    gen = torch.Generator().manual_seed(42)
    step = 0
    micro = 0
    accum_loss = 0.0
    t_start = time.perf_counter()
    losses: list[float] = []

    optimizer.zero_grad(set_to_none=True)
    for ep in range(args.epochs):
        perm = torch.randperm(len(samples), generator=gen).tolist()
        for idx in perm:
            if step >= total_opt_steps:
                break
            t_m0 = time.perf_counter()
            input_ids, labels = samples[idx]
            inp = input_ids.unsqueeze(0).to("cuda:0")
            attn = torch.ones_like(inp)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                hidden = text_backbone(input_ids=inp, attention_mask=attn).last_hidden_state
                t_fwd = time.perf_counter()
                shift_h = hidden[:, :-1, :].contiguous().view(-1, hidden.size(-1))
                shift_y = labels[1:].contiguous()
                valid_mask = shift_y != -100
                active_h = shift_h[valid_mask].to("cpu", dtype=torch.float32)
                active_y = shift_y[valid_mask]
                logits = torch.nn.functional.linear(active_h, lm_weight)
                loss_val = torch.nn.functional.cross_entropy(logits, active_y)
                loss = loss_val / args.grad_accum
            t_lm = time.perf_counter()
            if step == 0 and micro == 0:
                log(f"  phase fwd={t_fwd - t_m0:.2f}s lm_head={t_lm - t_fwd:.2f}s (ans_tok={int(valid_mask.sum())}), running backward...")
            loss.backward()
            t_m1 = time.perf_counter()
            raw_l = float(loss_val.detach().item())
            accum_loss += raw_l
            micro += 1
            if step == 0 and micro <= 3:
                log(f"  probe micro {micro}: seq={len(input_ids)} ans_tok={int(valid_mask.sum())} loss={raw_l:.4f} bwd={t_m1 - t_lm:.2f}s tot={t_m1 - t_m0:.2f}s vram={torch.cuda.max_memory_allocated()/(1024**3):.2f}GB")

            if micro % args.grad_accum == 0 or step == total_opt_steps - 1 and micro == total_micro:
                grad_norm = torch.nn.utils.clip_grad_norm_(trainable, 1.0)
                # Cosine schedule with 6-step warmup
                if step < 6:
                    scale = float(step + 1) / 6.0
                else:
                    prog = float(step - 6) / max(1, total_opt_steps - 6)
                    scale = 0.1 + 0.9 * 0.5 * (1.0 + math.cos(math.pi * prog))
                cur_lr = args.lr * scale
                for pg in optimizer.param_groups:
                    pg["lr"] = cur_lr
                optimizer.step()
                optimizer.zero_grad(set_to_none=True)
                step += 1
                mean_loss = accum_loss / args.grad_accum
                losses.append(mean_loss)
                accum_loss = 0.0
                elapsed = time.perf_counter() - t_start
                vram_gb = torch.cuda.max_memory_allocated() / (1024**3)
                log(
                    f"step {step:4d}/{total_opt_steps} | loss {mean_loss:.4f} | lr {cur_lr:.2e} | "
                    f"gnorm {float(grad_norm):.2f} | VRAM {vram_gb:.2f} GB | {elapsed / step:.1f}s/step"
                )
        if step >= total_opt_steps:
            break

    LORA_DIR.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(LORA_DIR))
    tokenizer.save_pretrained(str(LORA_DIR))
    result = {
        "status": "complete",
        "steps": step,
        "initial_loss": round(losses[0], 4) if losses else None,
        "final_loss": round(losses[-1], 4) if losses else None,
        "elapsed_s": round(time.perf_counter() - t_start, 2),
        "lora_dir": str(LORA_DIR),
    }
    (run_dir / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    log(f"QLORA_SFT_COMPLETE: {json.dumps(result)}")
    log_fp.close()

    del optimizer, model, trainable
    gc.collect()
    torch.cuda.empty_cache()
    return result


def merge_and_quantize(
    target_gguf: Path,
    *,
    allow_existing_overwrite: bool = False,
) -> None:
    validated_target = validate_isolated_model_output(
        target_gguf,
        protected_roots=DEFAULT_PROTECTED_ROOTS,
        protected_serving_aliases=(PRODUCTION_SERVING_GGUF_FORBIDDEN,),
        allow_existing_overwrite=allow_existing_overwrite,
    )
    torch, _, _, PeftModel, _, _, _, AutoTokenizer, _, Qwen3_5ForConditionalGeneration = _import_training_stack()
    print("\n=== STEP 2: CPU BF16 LoRA Merge ===", flush=True)
    if MERGED_HF_DIR.exists():
        shutil.rmtree(MERGED_HF_DIR)
    MERGED_HF_DIR.mkdir(parents=True, exist_ok=True)

    tokenizer = AutoTokenizer.from_pretrained(str(BASE_HF_DIR), trust_remote_code=False)
    cpu_base = Qwen3_5ForConditionalGeneration.from_pretrained(
        str(BASE_HF_DIR),
        torch_dtype=torch.bfloat16,
        device_map="cpu",
        low_cpu_mem_usage=True,
    )
    merged = PeftModel.from_pretrained(cpu_base, str(LORA_DIR)).merge_and_unload()
    merged.save_pretrained(str(MERGED_HF_DIR), safe_serialization=True, max_shard_size="4GB")
    tokenizer.save_pretrained(str(MERGED_HF_DIR))
    for extra in ("preprocessor_config.json", "generation_config.json", "LICENSE"):
        src = BASE_HF_DIR / extra
        if src.is_file():
            shutil.copy2(src, MERGED_HF_DIR / extra)
    (MERGED_HF_DIR / "NOTICE").write_text(
        "Symon 27B by SyMoNeuRaL\n"
        "Derived from Qwen/Qwen3.8-27B (Alibaba Cloud), licensed under the Apache License, Version 2.0.\n"
        "Fine-tuned via QLoRA SFT on Apache-2.0 OpenCodeInstruct and first-party SyMoNeuRaL alignment data.\n",
        encoding="utf-8",
    )
    del merged, cpu_base
    gc.collect()
    print("MERGED_HF_OK:", MERGED_HF_DIR, flush=True)

    print("\n=== STEP 3: Convert Merged HF -> BF16 GGUF ===", flush=True)
    if TMP_BF16_GGUF.exists():
        TMP_BF16_GGUF.unlink()
    subprocess.run(
        [
            "/home/google/SymonStack/.venv/bin/python",
            str(LLAMA_CONVERT),
            str(MERGED_HF_DIR),
            "--outtype",
            "bf16",
            "--outfile",
            str(TMP_BF16_GGUF),
        ],
        check=True,
    )

    print("\n=== STEP 4: Build Calibration Corpus & Run llama-imatrix ===", flush=True)
    calib_txt = Path("/tmp/symon27b_imatrix_calib.txt")
    calib_lines = []
    for raw in DATA_PATH.read_text(encoding="utf-8").splitlines()[:80]:
        if not raw.strip():
            continue
        obj = json.loads(raw)
        for m in obj.get("messages") or []:
            calib_lines.append(f"{m['role'].upper()}: {m['content']}")
    calib_txt.write_text("\n\n".join(calib_lines), encoding="utf-8")

    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = LLAMA_LIB
    subprocess.run(
        [
            str(LLAMA_IMATRIX),
            "-m",
            str(TMP_BF16_GGUF),
            "-f",
            str(calib_txt),
            "-o",
            str(IMATRIX_PATH),
            "--chunks",
            "16",
            "-c",
            "512",
            "-t",
            "16",
            "-ngl",
            "12",
        ],
        env=env,
        check=True,
    )

    print("\n=== STEP 5: Quantize Isolated Candidate GGUF with SyMoNeuRaL Metadata ===", flush=True)
    tmp_quant = validated_target.with_suffix(".gguf.tmp")
    if tmp_quant.exists():
        tmp_quant.unlink()
    validated_target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            str(LLAMA_QUANTIZE),
            "--imatrix",
            str(IMATRIX_PATH),
            "--override-kv",
            "general.name=str:Symon 27B",
            "--override-kv",
            "general.organization=str:SyMoNeuRaL",
            "--override-kv",
            "general.basename=str:symon-27b",
            "--override-kv",
            "general.license=str:apache-2.0",
            "--override-kv",
            "general.base_model.name=str:Qwen/Qwen3.8-27B",
            str(TMP_BF16_GGUF),
            str(tmp_quant),
            "IQ4_XS",
            "16",
        ],
        env=env,
        check=True,
    )
    published = safe_publish_isolated_artifact(
        tmp_quant,
        validated_target,
        protected_roots=DEFAULT_PROTECTED_ROOTS,
        protected_serving_aliases=(PRODUCTION_SERVING_GGUF_FORBIDDEN,),
        allow_existing_overwrite=allow_existing_overwrite,
    )
    if TMP_BF16_GGUF.exists():
        TMP_BF16_GGUF.unlink()
    shutil.rmtree(MERGED_HF_DIR, ignore_errors=True)
    print(f"SYMON_27B_GGUF_READY: {published} ({published.stat().st_size / (1024**3):.2f} GiB)", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--grad-accum", type=int, default=8)
    ap.add_argument("--max-seq-len", type=int, default=768)
    ap.add_argument("--lora-r", type=int, default=16)
    ap.add_argument("--lora-alpha", type=int, default=32)
    ap.add_argument("--lr", type=float, default=1.2e-4)
    ap.add_argument("--max-steps", type=int, default=0)
    ap.add_argument("--resume-lora", action="store_true")
    ap.add_argument("--skip-train", action="store_true")
    ap.add_argument("--skip-merge", action="store_true")
    ap.add_argument(
        "--output-dir",
        default="",
        help="Required isolated output directory for candidate GGUF export (production cache forbidden).",
    )
    ap.add_argument(
        "--output-gguf",
        default="",
        help="Explicit isolated output GGUF path (production cache/aliases forbidden).",
    )
    ap.add_argument(
        "--allow-overwrite-isolated",
        action="store_true",
        help="Allow overwriting an existing file inside an already-validated isolated directory.",
    )
    args = ap.parse_args()

    target_gguf: Path | None = None
    if not args.skip_merge:
        target_gguf = resolve_isolated_target_gguf(
            args.output_gguf or None,
            output_dir=args.output_dir or None,
            allow_existing_overwrite=bool(args.allow_overwrite_isolated),
        )

    if not args.skip_train:
        train_qlora(args)
    if not args.skip_merge:
        assert target_gguf is not None
        merge_and_quantize(target_gguf, allow_existing_overwrite=bool(args.allow_overwrite_isolated))


if __name__ == "__main__":
    main()
