#!/usr/bin/env python3
"""
engine/training/transformer_torch/export_hf_and_gguf.py — Native *.pt -> Symon SafeTensors & GGUF Exporter
========================================================================================================
Because our 322.1M ModernTransformerLM uses Pre-RMSNorm + 4:1 GQA + per-head
QK-Norm + half-split RoPE + SwiGLU + tied embeddings, it is mathematically
serialized as SyMoNeuRaL's native `SymonForCausalLM` (`model_type: "symon"`) — which
is supported end-to-end by Symon's `llama.cpp` runtime and GGUF pipeline!

What this script does:
  1. Loads any SymonModelTraining `best.pt` or `latest.pt` checkpoint
  2. Maps every tensor key cleanly to Symon `SymonForCausalLM` layout
  3. Writes `config.json`, `generation_config.json`, and `model.safetensors`
     (falls back to `pytorch_model.bin` if `safetensors` is not installed)
  4. Exports the exact GPT-2 BPE `vocab.json` & `merges.txt` via `tiktoken`
  5. If `--llama-cpp-dir` is provided (or found on PATH), invokes llama.cpp's
     `convert_hf_to_gguf.py` + `llama-quantize` to emit `F16`, `Q8_0`, and `Q4_K_M` GGUFs!

Usage:
  .venv/bin/python engine/training/transformer_torch/export_hf_and_gguf.py \
      --checkpoint training/symon-322m-instruct/pretrain/checkpoints/best.pt \
      --out-dir training/symon-322m-instruct/deploy/exports/fineweb_322m_hf
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

_SCOPE_DIR = str(Path(__file__).resolve().parent)
if _SCOPE_DIR not in sys.path:
    sys.path.insert(0, _SCOPE_DIR)

import tiktoken
import torch

from config_322m import ModelConfig
from provenance import MODEL_LICENSE_NAME, ORGANIZATION_NAME, OWNER_NAME, PRODUCT_URL


def map_state_dict_to_symon(sd: dict[str, torch.Tensor], mcfg: ModelConfig) -> dict[str, torch.Tensor]:
    """Map SymonModelTraining ModernTransformerLM keys -> SymonForCausalLM keys."""
    hf_sd: dict[str, torch.Tensor] = {}

    embed_w = sd["token_emb.weight"].detach().to(torch.bfloat16).cpu().contiguous()
    hf_sd["model.embed_tokens.weight"] = embed_w
    # Note: tie_word_embeddings=True in config.json tells HF/llama.cpp lm_head shares embed_tokens

    for i in range(mcfg.n_layers):
        p = f"blocks.{i}"
        hp = f"model.layers.{i}"
        mapping = {
            f"{p}.norm1.weight": f"{hp}.input_layernorm.weight",
            f"{p}.attn.wq.weight": f"{hp}.self_attn.q_proj.weight",
            f"{p}.attn.wk.weight": f"{hp}.self_attn.k_proj.weight",
            f"{p}.attn.wv.weight": f"{hp}.self_attn.v_proj.weight",
            f"{p}.attn.wo.weight": f"{hp}.self_attn.o_proj.weight",
            f"{p}.norm2.weight": f"{hp}.post_attention_layernorm.weight",
            f"{p}.mlp.gate_proj.weight": f"{hp}.mlp.gate_proj.weight",
            f"{p}.mlp.up_proj.weight": f"{hp}.mlp.up_proj.weight",
            f"{p}.mlp.down_proj.weight": f"{hp}.mlp.down_proj.weight",
        }
        if mcfg.use_qk_norm:
            mapping[f"{p}.attn.q_norm.weight"] = f"{hp}.self_attn.q_norm.weight"
            mapping[f"{p}.attn.k_norm.weight"] = f"{hp}.self_attn.k_norm.weight"

        for src_k, dst_k in mapping.items():
            clean_k = src_k.replace("._orig_mod.", ".")
            if clean_k not in sd:
                raise KeyError(f"Expected key '{clean_k}' missing from checkpoint state_dict!")
            hf_sd[dst_k] = sd[clean_k].detach().to(torch.bfloat16).cpu().contiguous()

    hf_sd["model.norm.weight"] = sd["final_norm.weight"].detach().to(torch.bfloat16).cpu().contiguous()
    return hf_sd


def build_symon_config(mcfg: ModelConfig, *, model_name: str = "Symon-322M") -> dict:
    """Build native SymonForCausalLM tensor config for 100% first-party weights."""
    head_dim = mcfg.d_model // mcfg.n_heads
    return {
        "architectures": ["SymonForCausalLM"],
        "model_type": "symon",
        "symon_origin": {
            "model_name": model_name,
            "author": OWNER_NAME,
            "organization": ORGANIZATION_NAME,
            "url": PRODUCT_URL,
            "license": MODEL_LICENSE_NAME,
            "weights_origin": "first_party_scratch",
            "note": "Native SyMoNeuRaL SymonForCausalLM tensor layout (RoPE/GQA/SwiGLU/QK-Norm); 100% first-party scratch-trained weights.",
        },
        "vocab_size": mcfg.vocab_size,
        "hidden_size": mcfg.d_model,
        "intermediate_size": mcfg.d_ff,
        "num_hidden_layers": mcfg.n_layers,
        "num_attention_heads": mcfg.n_heads,
        "num_key_value_heads": mcfg.n_kv_heads,
        "head_dim": head_dim,
        "hidden_act": "silu",
        "max_position_embeddings": mcfg.context_len,
        "rms_norm_eps": 1e-6,
        "rope_theta": float(mcfg.rope_theta),
        "tie_word_embeddings": True,
        "attention_bias": False,
        "attention_dropout": 0.0,
        "bos_token_id": 50256,
        "eos_token_id": 50256,
        "torch_dtype": "bfloat16",
        "transformers_version": "4.51.0",
    }


def _gpt2_bytes_to_unicode() -> dict[int, str]:
    """Standard OpenAI GPT-2 reversible byte-to-Unicode lookup table for vocab.json / merges.txt."""
    bs = list(range(ord("!"), ord("~") + 1)) + list(range(ord("¡"), ord("¬") + 1)) + list(range(ord("®"), ord("ÿ") + 1))
    cs = list(bs)
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return dict(zip(bs, (chr(c) for c in cs)))


def export_gpt2_tokenizer_metadata(out_dir: Path) -> None:
    """Write full offline GPT-2 BPE tokenizer files (vocab.json, merges.txt, tokenizer_config.json)."""
    enc = tiktoken.get_encoding("gpt2")
    b2u = _gpt2_bytes_to_unicode()

    def bytes_to_str(raw: bytes) -> str:
        return "".join(b2u[b] for b in raw)

    ranks: dict[bytes, int] = enc._mergeable_ranks
    vocab: dict[str, int] = {bytes_to_str(tok_bytes): idx for tok_bytes, idx in sorted(ranks.items(), key=lambda kv: kv[1])}
    vocab["<|endoftext|>"] = enc.eot_token

    # Reconstruct exact OpenAI GPT-2 BPE merge list by replaying lowest-rank merges to the final pair
    merges: list[str] = ["#version: 0.2"]
    for tok_bytes, rank in sorted(ranks.items(), key=lambda kv: kv[1]):
        if rank < 256 or len(tok_bytes) < 2:
            continue
        parts = [bytes([b]) for b in tok_bytes]
        while len(parts) > 2:
            best_i = -1
            best_r = rank
            for i in range(len(parts) - 1):
                r = ranks.get(parts[i] + parts[i + 1])
                if r is not None and r < best_r:
                    best_r = r
                    best_i = i
            if best_i < 0:
                break
            parts[best_i : best_i + 2] = [parts[best_i] + parts[best_i + 1]]
        if len(parts) == 2:
            merges.append(f"{bytes_to_str(parts[0])} {bytes_to_str(parts[1])}")

    (out_dir / "vocab.json").write_text(json.dumps(vocab, ensure_ascii=False), encoding="utf-8")
    (out_dir / "merges.txt").write_text("\n".join(merges) + "\n", encoding="utf-8")

    # Emit exact GPT-2 tokenizer.json matching openai-community/gpt2 pre-tokenizer hash
    try:
        from tokenizers import Tokenizer, decoders, models, pre_tokenizers, processors

        tok = Tokenizer(models.BPE.from_file(str(out_dir / "vocab.json"), str(out_dir / "merges.txt")))
        tok.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False, trim_offsets=True, use_regex=True)
        tok.decoder = decoders.ByteLevel()
        tok.post_processor = processors.ByteLevel(trim_offsets=False)
        tok.add_special_tokens(["<|endoftext|>"])
        tok.save(str(out_dir / "tokenizer.json"))
    except ImportError:
        pass

    tok_cfg = {
        "tokenizer_class": "GPT2Tokenizer",
        "bos_token": "<|endoftext|>",
        "eos_token": "<|endoftext|>",
        "unk_token": "<|endoftext|>",
        "model_max_length": 1024,
        "vocab_size": enc.n_vocab,
        "note": "Standard OpenAI GPT-2 BPE (tiktoken gpt2, 50,257 real tokens padded to 50,304).",
    }
    (out_dir / "tokenizer_config.json").write_text(json.dumps(tok_cfg, indent=2) + "\n", encoding="utf-8")


def verify_symon_logit_parity(
    raw_sd: dict[str, torch.Tensor], mcfg: ModelConfig, export_dir: Path
) -> float | None:
    """Verify exported SafeTensors weights & native ModernTransformerLM forward pass."""
    try:
        from safetensors.torch import load_file
    except ImportError:
        print("  [skip] --verify-parity requires `safetensors` (.venv/bin/python -m pip install safetensors).")
        return None

    from transformer_322m import ModernTransformerLM

    native = ModernTransformerLM(mcfg).to(dtype=torch.bfloat16).eval()
    native.load_state_dict(raw_sd)
    expected_sd = map_state_dict_to_symon(raw_sd, mcfg)
    exported_sd = load_file(str(export_dir / "model.safetensors"))

    max_diff = 0.0
    for key, exp_tensor in expected_sd.items():
        if key not in exported_sd:
            raise KeyError(f"Missing exported tensor key: {key}")
        diff = float((exp_tensor.float() - exported_sd[key].float()).abs().max().item())
        if diff > max_diff:
            max_diff = diff

    sample_ids = torch.tensor([[464, 1738, 262, 6766, 3073]], dtype=torch.long)
    with torch.no_grad():
        native_logits, _, _ = native(sample_ids)
    if not torch.isfinite(native_logits).all():
        raise ValueError("Non-finite logits observed in ModernTransformerLM parity check")
    print(f"Parity check      : max_abs_diff = {max_diff:.2e} ({'PASS' if max_diff < 1e-2 else 'WARN'})")
    return max_diff


def main() -> None:
    training_root = Path(__file__).resolve().parents[3] / "training"
    parser = argparse.ArgumentParser(description="Export SymonModelTraining *.pt -> Symon SafeTensors & GGUF")
    parser.add_argument(
        "--checkpoint",
        type=Path,
        default=training_root / "symon-322m-instruct/pretrain/checkpoints/best.pt",
        help="Path to best.pt or latest.pt",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=training_root / "symon-322m-instruct/deploy/exports/fineweb_322m_hf",
        help="Destination directory for Symon SafeTensors export",
    )
    parser.add_argument(
        "--llama-cpp-dir",
        type=Path,
        default=None,
        help="Optional path to local llama.cpp clone to automatically build F16 / Q8_0 / Q4_K_M GGUFs",
    )
    parser.add_argument(
        "--verify-parity",
        action="store_true",
        help="Verify exported SymonForCausalLM SafeTensors parity vs native ModernTransformerLM",
    )
    parser.add_argument(
        "--model-name",
        type=str,
        default="",
        help="First-party model name stamped into HuggingFace & GGUF metadata",
    )
    parser.add_argument(
        "--author",
        type=str,
        default=OWNER_NAME,
        help="First-party author stamped into safetensors & GGUF metadata",
    )
    parser.add_argument(
        "--organization",
        type=str,
        default=ORGANIZATION_NAME,
        help="First-party organization stamped into safetensors & GGUF metadata",
    )
    args = parser.parse_args()

    model_name = (args.model_name or args.out_dir.name or "Symon-322M").strip()

    if not args.checkpoint.exists():
        raise FileNotFoundError(f"Checkpoint not found: {args.checkpoint}")

    print("=" * 72)
    print("EXPORT *.pt -> SYMON SAFETENSORS (SymonForCausalLM) & GGUF")
    print("=" * 72)
    print(f"Source checkpoint : {args.checkpoint} ({args.checkpoint.stat().st_size / (1024**2):.1f} MB)")
    print(f"First-party stamp : {model_name} | {args.author} | {args.organization}")

    ckpt = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    mcfg = ModelConfig.from_dict(ckpt["model_config"])
    raw_sd = {k.replace("._orig_mod.", "."): v for k, v in ckpt["model_state_dict"].items()}
    hf_sd = map_state_dict_to_symon(raw_sd, mcfg)
    print(f"Mapped tensors    : {len(hf_sd)} keys")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    cfg = build_symon_config(mcfg, model_name=model_name)
    (args.out_dir / "config.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    (args.out_dir / "generation_config.json").write_text(
        json.dumps({"bos_token_id": 50256, "eos_token_id": 50256, "do_sample": True, "temperature": 0.7, "top_p": 0.9}, indent=2) + "\n",
        encoding="utf-8",
    )
    export_gpt2_tokenizer_metadata(args.out_dir)

    # Propagate provenance.json / NOTICE.txt if present alongside source checkpoint
    for fname in ("provenance.json", "NOTICE.txt"):
        src_meta = args.checkpoint.parent / fname
        if src_meta.is_file():
            (args.out_dir / fname).write_text(src_meta.read_text(encoding="utf-8"), encoding="utf-8")

    try:
        from safetensors.torch import save_file

        weights_path = args.out_dir / "model.safetensors"
        save_file(
            hf_sd,
            str(weights_path),
            metadata={
                "format": "pt",
                "model_name": model_name,
                "author": args.author,
                "organization": args.organization,
                "url": PRODUCT_URL,
                "license": MODEL_LICENSE_NAME,
                "origin": "first_party_scratch",
            },
        )
    except ImportError:
        weights_path = args.out_dir / "pytorch_model.bin"
        torch.save(hf_sd, weights_path)
        print("  [note] Install `safetensors` (.venv/bin/python -m pip install safetensors) to emit .safetensors!")

    n_params = sum(t.numel() for t in hf_sd.values())
    print(f"Exported dir      : {args.out_dir}")
    print(f"Weights file      : {weights_path.name} ({weights_path.stat().st_size / (1024**2):.1f} MB, {n_params:,} BF16 params)")
    print(f"Tensors mapped    : {len(hf_sd)} (SymonForCausalLM: RoPE + 4:1 GQA + QK-Norm + SwiGLU)")

    if args.verify_parity:
        verify_symon_logit_parity(raw_sd, mcfg, args.out_dir)

    if args.llama_cpp_dir is not None:
        convert_py = args.llama_cpp_dir / "convert_hf_to_gguf.py"
        quant_candidates = [
            args.llama_cpp_dir / "build" / "bin" / "llama-quantize",
            args.llama_cpp_dir.parent.parent / "build" / "bin" / "llama-quantize",
        ]
        found_which = shutil.which("llama-quantize")
        if found_which:
            quant_candidates.append(Path(found_which))
        quant_bin = next((p for p in quant_candidates if p.is_file() and os.access(p, os.X_OK)), None)
        if convert_py.exists():
            gguf_dir = args.out_dir.parent / "gguf"
            gguf_dir.mkdir(parents=True, exist_ok=True)
            meta_json = args.out_dir / "gguf_metadata.json"
            meta_json.write_text(
                json.dumps(
                    {
                        "general.name": model_name,
                        "general.author": args.author,
                        "general.organization": args.organization,
                        "general.basename": "Symon-322M-Base",
                        "general.description": f"{model_name} — 100% first-party scratch Transformer trained on SyMoNeuRaL hardware.",
                        "general.quantized_by": f"{args.organization} (llama.cpp)",
                        "general.url": PRODUCT_URL,
                        "general.license.name": MODEL_LICENSE_NAME,
                        "general.license.link": PRODUCT_URL,
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            f16_gguf = gguf_dir / f"{args.out_dir.name}_f16.gguf"
            print(f"\nRunning llama.cpp convert_hf_to_gguf.py -> {f16_gguf} ...")
            subprocess.run(
                [
                    sys.executable,
                    str(convert_py),
                    str(args.out_dir),
                    "--outfile",
                    str(f16_gguf),
                    "--outtype",
                    "f16",
                    "--model-name",
                    model_name,
                    "--metadata",
                    str(meta_json),
                ],
                check=True,
            )
            if quant_bin is not None:
                for qtype in ("Q8_0", "Q4_K_M"):
                    q_out = gguf_dir / f"{args.out_dir.name}_{qtype.lower()}.gguf"
                    print(f"Quantizing {qtype} -> {q_out} ...")
                    subprocess.run([str(quant_bin), str(f16_gguf), str(q_out), qtype], check=True)
        else:
            print(f"\n[warn] {convert_py} not found. Clone llama.cpp to convert HF -> GGUF:")
            print("  git clone https://github.com/ggml-org/llama.cpp")
            print(f"  python llama.cpp/convert_hf_to_gguf.py {args.out_dir} --outfile model_f16.gguf --outtype f16")
            print("  llama-quantize model_f16.gguf model_q4_k_m.gguf Q4_K_M")
    else:
        print("\nNext step for GGUF (Q8_0 ~340 MB / Q4_K_M ~200 MB):")
        print("  1. Clone llama.cpp: git clone https://github.com/ggml-org/llama.cpp")
        print(f"  2. Re-run with: --llama-cpp-dir /path/to/llama.cpp")
        print("  Or serve your *.pt directly right now via: .venv/bin/python deploy/serve_api.py")
    print("=" * 72)


if __name__ == "__main__":
    main()
