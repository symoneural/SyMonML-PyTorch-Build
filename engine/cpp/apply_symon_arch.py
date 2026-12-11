#!/usr/bin/env python3
"""
engine/cpp/apply_symon_arch.py
==============================
Idempotently registers SyMoNeuRaL's native dense causal Transformer architecture
(`LLM_ARCH_SYMON` / `"symon"` / `SymonForCausalLM`) inside the vendored
`engine/cpp/src/llama.cpp` source tree (both C++ runtime & Python GGUF converter).

Running `convert_hf_to_gguf.py` and `llama-quantize` on `SymonForCausalLM`
(`model_type: "symon"`) checkpoints then writes `general.architecture = "symon"`
into every exported `.gguf` binary instead of third-party architecture tags.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
DEFAULT_LLAMA_DIR = ROOT / "src" / "llama.cpp"


def _patch_once(path: Path, anchor: str, addition: str, *, after: bool = True) -> bool:
    """Insert `addition` relative to `anchor` in `path` if not already present."""
    text = path.read_text(encoding="utf-8")
    if addition.strip() in text:
        return False
    if anchor not in text:
        raise RuntimeError(f"Anchor not found in {path}:\n{anchor!r}")
    replacement = f"{anchor}{addition}" if after else f"{addition}{anchor}"
    path.write_text(text.replace(anchor, replacement, 1), encoding="utf-8")
    return True


def _replace_once(path: Path, target: str, replacement: str) -> bool:
    """Replace `target` with `replacement` in `path` unless already applied."""
    text = path.read_text(encoding="utf-8")
    if replacement in text:
        return False
    if target not in text:
        raise RuntimeError(f"Target not found in {path}:\n{target!r}")
    path.write_text(text.replace(target, replacement, 1), encoding="utf-8")
    return True


def _patch_gguf_constants(constants_path: Path) -> bool:
    text = constants_path.read_text(encoding="utf-8")
    changed = False

    if "SYMON" not in text or "MODEL_ARCH.SYMON" not in text:
        enum_match = re.search(r"^(    QWEN3\s*=\s*auto\(\)\r?\n)", text, flags=re.MULTILINE)
        if not enum_match:
            raise RuntimeError(f"MODEL_ARCH.QWEN3 enum anchor missing in {constants_path}")
        if not re.search(r"^\s+SYMON\s*=\s*auto\(\)", text, flags=re.MULTILINE):
            text = text.replace(enum_match.group(1), f"{enum_match.group(1)}    SYMON            = auto()\n", 1)
            changed = True

    if 'MODEL_ARCH.SYMON:' not in text:
        name_match = re.search(r'^(    MODEL_ARCH\.QWEN3:\s*"qwen3",\r?\n)', text, flags=re.MULTILINE)
        if not name_match:
            raise RuntimeError(f"MODEL_ARCH_NAMES.QWEN3 anchor missing in {constants_path}")
        text = text.replace(
            name_match.group(1),
            f'{name_match.group(1)}    MODEL_ARCH.SYMON:            "symon",\n',
            1,
        )
        changed = True

    # Ensure MODEL_TENSORS[MODEL_ARCH.SYMON] has the exact dense RoPE+GQA+QK-Norm tensor list.
    tensors_match = re.search(
        r"(    MODEL_ARCH\.QWEN3:\s*\[.*?\n    \],)",
        text,
        flags=re.DOTALL,
    )
    if not tensors_match:
        raise RuntimeError(f"MODEL_TENSORS[MODEL_ARCH.QWEN3] block missing in {constants_path}")
    qwen3_block = tensors_match.group(1)
    symon_block = qwen3_block.replace("MODEL_ARCH.QWEN3:", "MODEL_ARCH.SYMON:", 1)
    if "    MODEL_ARCH.SYMON: [" not in text and "MODEL_ARCH.SYMON:        [" not in text:
        text = text.replace(qwen3_block, f"{qwen3_block}\n{symon_block}", 1)
        changed = True

    if changed:
        constants_path.write_text(text, encoding="utf-8")
    return changed


def apply_symon_arch(llama_dir: Path) -> list[str]:
    """Patch llama.cpp C++ headers, graph dispatch, and Python GGUF converters for LLM_ARCH_SYMON."""
    changed_files: list[str] = []

    arch_h = llama_dir / "src" / "llama-arch.h"
    if _patch_once(arch_h, "    LLM_ARCH_QWEN3,\n", "    LLM_ARCH_SYMON,\n"):
        changed_files.append(str(arch_h.relative_to(llama_dir)))

    arch_cpp = llama_dir / "src" / "llama-arch.cpp"
    if _patch_once(
        arch_cpp,
        '    { LLM_ARCH_QWEN3,            "qwen3"            },\n',
        '    { LLM_ARCH_SYMON,            "symon"            },\n',
    ):
        changed_files.append(str(arch_cpp.relative_to(llama_dir)))

    model_cpp = llama_dir / "src" / "llama-model.cpp"
    c1 = _patch_once(model_cpp, "        case LLM_ARCH_QWEN3:\n", "        case LLM_ARCH_SYMON:\n")
    c2 = _patch_once(model_cpp, "            case LLM_ARCH_QWEN3:\n", "            case LLM_ARCH_SYMON:\n")
    c3 = _patch_once(model_cpp, "        case LLM_ARCH_QWEN3:\n", "        case LLM_ARCH_SYMON:\n")
    # Note: line 116 and line 3935 both have 8-space indent; c1 patches the first, c3 patches the second!
    if "case LLM_ARCH_SYMON:" in model_cpp.read_text(encoding="utf-8"):
        # Verify BOTH 8-space occurrences received LLM_ARCH_SYMON cleanly.
        mtxt = model_cpp.read_text(encoding="utf-8")
        # If only first 8-space occurrence was patched because guard `in text` saw the first match:
        if mtxt.count("        case LLM_ARCH_SYMON:\n") < 2:
            parts = mtxt.rsplit("        case LLM_ARCH_QWEN3:\n", 1)
            if len(parts) == 2:
                model_cpp.write_text(
                    "        case LLM_ARCH_SYMON:\n        case LLM_ARCH_QWEN3:\n".join(parts),
                    encoding="utf-8",
                )
                c3 = True
    if c1 or c2 or c3:
        changed_files.append(str(model_cpp.relative_to(llama_dir)))

    graph_cpp = llama_dir / "src" / "llama-graph.cpp"
    if _replace_once(
        graph_cpp,
        "if (arch == LLM_ARCH_QWEN3 || arch == LLM_ARCH_QWEN3VL) {",
        "if (arch == LLM_ARCH_SYMON || arch == LLM_ARCH_QWEN3 || arch == LLM_ARCH_QWEN3VL) {",
    ):
        changed_files.append(str(graph_cpp.relative_to(llama_dir)))

    constants_py = llama_dir / "gguf-py" / "gguf" / "constants.py"
    if _patch_gguf_constants(constants_py):
        changed_files.append(str(constants_py.relative_to(llama_dir)))

    conv_init = llama_dir / "conversion" / "__init__.py"
    if _patch_once(
        conv_init,
        '    "Qwen3ForCausalLM": "qwen",\n',
        '    "SymonForCausalLM": "qwen",\n    "SymonModel": "qwen",\n',
    ):
        changed_files.append(str(conv_init.relative_to(llama_dir)))

    conv_base = llama_dir / "conversion" / "base.py"
    if _patch_once(
        conv_base,
        "            gguf.MODEL_ARCH.QWEN3,\n",
        "            gguf.MODEL_ARCH.SYMON,\n",
    ):
        changed_files.append(str(conv_base.relative_to(llama_dir)))

    conv_qwen = llama_dir / "conversion" / "qwen.py"
    symon_cls = (
        '\n\n@ModelBase.register("SymonForCausalLM", "SymonModel")\n'
        "class SymonModel(Qwen3Model):\n"
        "    model_arch = gguf.MODEL_ARCH.SYMON\n"
    )
    if "@ModelBase.register(\"SymonForCausalLM\"" not in conv_qwen.read_text(encoding="utf-8"):
        anchor = "    model_arch = gguf.MODEL_ARCH.QWEN3\n"
        txt = conv_qwen.read_text(encoding="utf-8")
        if anchor not in txt:
            raise RuntimeError(f"Qwen3Model anchor missing in {conv_qwen}")
        # Insert SymonModel cleanly right after Qwen3Model definition (after line with pass/body or at end of Qwen3Model)
        idx = txt.index(anchor)
        # Find the next top-level class/@ decorator or EOF after anchor
        rest = txt[idx + len(anchor):]
        next_def = re.search(r"\n(?=@|class )", rest)
        insert_at = idx + len(anchor) + (next_def.start() if next_def else len(rest))
        txt = txt[:insert_at] + symon_cls + txt[insert_at:]
        conv_qwen.write_text(txt, encoding="utf-8")
        changed_files.append(str(conv_qwen.relative_to(llama_dir)))

    return changed_files


def main() -> None:
    """CLI entry point to register `LLM_ARCH_SYMON` (`symon`) inside a llama.cpp checkout."""
    parser = argparse.ArgumentParser(description="Register LLM_ARCH_SYMON (symon) in llama.cpp")
    parser.add_argument("--llama-dir", type=Path, default=DEFAULT_LLAMA_DIR)
    args = parser.parse_args()
    if not args.llama_dir.is_dir():
        print(f"ERROR: llama.cpp dir not found: {args.llama_dir}", file=sys.stderr)
        sys.exit(2)
    changed = apply_symon_arch(args.llama_dir)
    if changed:
        print(f"OK: Patched Symon architecture in {len(changed)} files: {', '.join(changed)}")
    else:
        print("OK: Symon architecture already registered in llama.cpp (no changes needed).")


if __name__ == "__main__":
    main()
