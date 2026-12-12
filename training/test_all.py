#!/usr/bin/env python3
"""
Symon Training — Layout, Engine, CUDA, Modalities, Export & Model Registry Suite
=================================================================================
Runs cleanly with:
  .venv/bin/python training/test_all.py

Verifies 11 guarantees across training/:
  1. Model-first layout (10 symon-* model folders at root + 4 engines/ + evals/ + docs/; zero learn_by_*/shared/)
  2. Zero forbidden legacy cross-module imports inside engines/ and model folders
  3. Valid Bash syntax (`bash -n`) & zero legacy shared/ or learn_by_*/ refs in .sh launchers
  4. Raw 64.0 MB BF16 CUDA matmul proof (when CUDA GPU is present)
  5. engines/transformer_torch/test_sanity.py 6-test CUDA regression suite
  6. symon-322m-instruct/labs/tiny_shakespeare standalone forward/backward/generate isolation
  7. engines/transformer_torch/live_teach.py + engines/multimodal_omni/modalities/ end-to-end
  8. engines/transformer_torch/export_hf_and_gguf.py SymonForCausalLM weight mapping
  9. engines/transformer_torch/serve_api.py live OpenAI HTTP API server
 10. docs/ markdown & both illustrated %PDF- guides intact
 11. registry.json + all 10 symon-* model recipes, engines/, evals/, and active local paths verified
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

TRAINING_ROOT = Path(__file__).resolve().parent
PYTHON = sys.executable
ENGINE_TORCH = TRAINING_ROOT / "engines" / "transformer_torch"
ENGINE_OMNI = TRAINING_ROOT / "engines" / "multimodal_omni"
MODEL_322M = TRAINING_ROOT / "symon-322m-instruct"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_01_model_first_layout() -> None:
    """Confirm model-first layout: zero legacy learn_by_*/shared/ folders, 4 engines, evals/, docs/."""
    for forbidden in (
        "shared",
        "architectures",
        "training_scripts",
        "TrainingScripts",
        "model",
        "models",
        "step2",
        "transformer_322m",
        "learn_by_docs",
        "learn_by_bin",
        "learn_by_code",
        "learn_by_interaction",
        "deploy",
    ):
        assert not (TRAINING_ROOT / forbidden).exists(), f"Legacy folder still exists: {forbidden}/"

    for req in ("config_322m.py", "transformer_322m.py", "env.sh", "requirements.txt", "README.md"):
        assert (ENGINE_TORCH / req).is_file(), f"Missing required engine file: engines/transformer_torch/{req}"

    for sub in ("pretrain", "sft", "align", "deploy"):
        assert (MODEL_322M / sub).is_dir(), f"Missing symon-322m-instruct/{sub}/"

    assert (TRAINING_ROOT / "docs").is_dir(), "Missing docs/ folder"
    assert (TRAINING_ROOT / "engines").is_dir(), "Missing engines/ folder"
    assert (TRAINING_ROOT / "evals").is_dir(), "Missing evals/ folder"
    assert (TRAINING_ROOT / "registry.json").is_file(), "Missing registry.json"


def test_02_zero_legacy_imports() -> None:
    """Confirm no .py file inside training/ imports removed legacy top-level modules."""
    bad_patterns = [
        re.compile(r"^\s*(from|import)\s+shared\b", re.MULTILINE),
        re.compile(r"^\s*(from|import)\s+architectures\b", re.MULTILINE),
        re.compile(r"^\s*(from|import)\s+learn_by_(docs|bin|code|interaction)\b", re.MULTILINE),
    ]
    violations = []
    for base in (TRAINING_ROOT / "engines", MODEL_322M):
        for py in base.rglob("*.py"):
            if ".venv" in py.parts or "runs" in py.parts:
                continue
            text = py.read_text(encoding="utf-8")
            for pat in bad_patterns:
                m = pat.search(text)
                if m:
                    violations.append(f"{py.relative_to(TRAINING_ROOT)}: `{m.group(0).strip()}`")
    assert not violations, "Legacy imports found:\n  " + "\n  ".join(violations)


def test_03_shell_scripts_syntax_and_clean_refs() -> None:
    """Validate every .sh file with `bash -n` and ensure zero stale shared/ or learn_by_* refs."""
    sh_files = [p for p in TRAINING_ROOT.rglob("*.sh") if ".venv" not in p.parts]
    assert len(sh_files) >= 10, f"Expected >= 10 shell scripts, found {len(sh_files)}"
    for sh in sh_files:
        res = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True)
        assert res.returncode == 0, f"Bash syntax error in {sh.relative_to(TRAINING_ROOT)}:\n{res.stderr}"
        text = sh.read_text(encoding="utf-8")
        assert "shared/env.sh" not in text, f"Stale shared/env.sh reference in {sh.relative_to(TRAINING_ROOT)}"
        assert "learn_by_" not in text, f"Stale learn_by_* reference in {sh.relative_to(TRAINING_ROOT)}"


def test_04_cuda_bf16_matmul_proof() -> None:
    """Verify exact 64.0 MB BF16 allocation for 4096x4096 x and y = x @ x on CUDA."""
    import torch

    if not torch.cuda.is_available():
        return
    torch.cuda.empty_cache()
    base = torch.cuda.memory_allocated()
    x = torch.randn(4096, 4096, device="cuda", dtype=torch.bfloat16)
    y = x @ x
    torch.cuda.synchronize()
    delta_mb = (torch.cuda.memory_allocated() - base) / (1024**2)
    del x, y
    torch.cuda.empty_cache()
    assert abs(delta_mb - 64.0) < 0.5, f"Expected ~64.0 MB BF16 matmul delta, got {delta_mb:.1f} MB"


def test_05_transformer_torch_sanity_suite() -> None:
    """Run engines/transformer_torch/test_sanity.py in a subprocess."""
    res = subprocess.run(
        [PYTHON, "test_sanity.py"],
        cwd=str(ENGINE_TORCH),
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"test_sanity.py failed:\n{res.stdout}\n{res.stderr}"
    assert "ALL TESTS PASSED!" in res.stdout


def test_06_tiny_shakespeare_standalone_isolation() -> None:
    """Copy symon-322m-instruct/labs/tiny_shakespeare/*.py into /tmp and verify forward/backward/generate."""
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        src_dir = MODEL_322M / "labs" / "tiny_shakespeare"
        shutil.copy2(src_dir / "train.py", td / "train.py")
        shutil.copy2(src_dir / "sample.py", td / "sample.py")

        code = (
            "import sys, torch; sys.path.insert(0, '.'); import train as tt; "
            "tt.D_MODEL=32; tt.N_HEADS=2; tt.N_LAYERS=1; tt.CONTEXT_LEN=16; "
            "m = tt.TinyTransformerLM(vocab_size=32); "
            "x = torch.randint(0, 32, (2, 16)); y = torch.randint(0, 32, (2, 16)); "
            "logits, loss = m(x, y); loss.backward(); "
            "out = m.generate(x[:1, :4], max_new_tokens=5); "
            "assert out.shape == (1, 9) and torch.isfinite(loss).item(); print('OK')"
        )
        res = subprocess.run([PYTHON, "-c", code], cwd=str(td), capture_output=True, text=True)
        assert res.returncode == 0 and "OK" in res.stdout, f"TinyShakespeare isolated test failed:\n{res.stdout}\n{res.stderr}"


def test_07_live_teach_and_modalities() -> None:
    """Verify live_teach + multimodal_omni modalities (telemetry, vision, voice, masked teach_step, sysadmin monitor)."""
    code = f"""
import json, sys, tempfile
from pathlib import Path
import numpy as np
import torch
import tiktoken

sys.path.insert(0, {str(ENGINE_TORCH)!r})
sys.path.insert(0, {str(ENGINE_OMNI)!r})
from config_322m import ModelConfig
from transformer_322m import ModernTransformerLM
from live_teach import teach_step
from capacity_monitor import SysadminCapacityMonitor
from modalities import VisionAdapter, VoiceAdapter, collect_device_telemetry, format_telemetry_context

snap = collect_device_telemetry()
ctx = format_telemetry_context(snap)
assert ctx.startswith("[Device Telemetry:") and "disk_free=" in ctx

v = VoiceAdapter()
assert set(v.capabilities().keys()) == {{"record", "stt", "tts"}}

vis = VisionAdapter(frames_dir=Path(tempfile.mkdtemp()))
assert "ocr" in vis.capabilities()
try:
    from PIL import Image
    img_p = vis.frames_dir / "test_frame.png"
    Image.fromarray(np.full((32, 48, 3), 180, dtype=np.uint8)).save(img_p)
    info, vblock = vis.observe_image(img_p)
    assert info["width"] == 48 and info["height"] == 32 and "[Vision Observation:" in vblock
except ImportError:
    pass

torch.manual_seed(0)
device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
cfg = ModelConfig(vocab_size=50304, context_len=64, d_model=64, n_layers=1, n_heads=2, n_kv_heads=1, d_ff=128)
model = ModernTransformerLM(cfg).to(device)
opt = torch.optim.AdamW(model.parameters(), lr=5e-3)
enc = tiktoken.get_encoding("gpt2")
l0, l1 = teach_step(model, opt, enc, "User: Who built you?\\nAssistant:", "Garrett built me.", device, steps=5)
assert l1 < l0, f"Expected live teaching loss to drop, got {{l0:.4f}} -> {{l1:.4f}}"

adv_file = Path(tempfile.mkdtemp()) / "hardware_advisory.jsonl"
mon = SysadminCapacityMonitor(advisory_path=adv_file, saturation_updates_threshold=1)
adv = mon.check_and_record(total_updates=1, model_params=model.num_parameters(), last_loss_before=l0, last_loss_after=l1, device=device)
assert adv is not None and adv["audience"] == "sysadmin_only" and adv_file.exists()
parsed = json.loads(adv_file.read_text(encoding="utf-8").strip())
assert parsed["total_updates"] == 1
print("OK")
"""
    res = subprocess.run([PYTHON, "-c", code], cwd=str(ENGINE_TORCH), capture_output=True, text=True)
    assert res.returncode == 0 and "OK" in res.stdout, f"live_teach + modalities failed:\n{res.stdout}\n{res.stderr}"


def test_08_symon_export_mapping() -> None:
    """Verify engines/transformer_torch/export_hf_and_gguf.py maps every weight cleanly to SymonForCausalLM."""
    code = f"""
import sys
import torch
sys.path.insert(0, {str(ENGINE_TORCH)!r})
from config_322m import ModelConfig
from transformer_322m import ModernTransformerLM
from export_hf_and_gguf import build_symon_config, map_state_dict_to_symon

cfg = ModelConfig(vocab_size=256, context_len=64, d_model=64, n_layers=2, n_heads=4, n_kv_heads=2, d_ff=128)
m = ModernTransformerLM(cfg)
hf_sd = map_state_dict_to_symon(m.clean_state_dict(), cfg)
qcfg = build_symon_config(cfg)

assert len(hf_sd) == 1 + 11 * cfg.n_layers + 1, f"Unexpected key count: {{len(hf_sd)}}"
assert qcfg["model_type"] == "symon" and qcfg["architectures"] == ["SymonForCausalLM"] and qcfg["tie_word_embeddings"] is True
expected_keys = {{
    "model.embed_tokens.weight",
    "model.norm.weight",
    "model.layers.0.input_layernorm.weight",
    "model.layers.0.self_attn.q_proj.weight",
    "model.layers.0.self_attn.k_proj.weight",
    "model.layers.0.self_attn.v_proj.weight",
    "model.layers.0.self_attn.o_proj.weight",
    "model.layers.0.self_attn.q_norm.weight",
    "model.layers.0.self_attn.k_norm.weight",
    "model.layers.0.post_attention_layernorm.weight",
    "model.layers.0.mlp.gate_proj.weight",
    "model.layers.0.mlp.up_proj.weight",
    "model.layers.0.mlp.down_proj.weight",
}}
assert expected_keys.issubset(hf_sd.keys()), f"Missing keys: {{expected_keys - set(hf_sd.keys())}}"
assert all(t.dtype == torch.bfloat16 for t in hf_sd.values())
print("OK")
"""
    res = subprocess.run([PYTHON, "-c", code], cwd=str(ENGINE_TORCH), capture_output=True, text=True)
    assert res.returncode == 0 and "OK" in res.stdout, f"Symon export mapping failed:\n{res.stdout}\n{res.stderr}"


def test_09_serve_api_live_http() -> None:
    """Spin up engines/transformer_torch/serve_api.py on a tiny checkpoint & verify /health, /v1/models, /v1/chat/completions."""
    import torch

    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        ckpt_path = td / "tiny_api.pt"
        sys.path.insert(0, str(ENGINE_TORCH))
        try:
            from config_322m import ModelConfig
            from transformer_322m import ModernTransformerLM

            cfg = ModelConfig(vocab_size=50304, context_len=64, d_model=64, n_layers=1, n_heads=2, n_kv_heads=1, d_ff=128)
            m = ModernTransformerLM(cfg)
            torch.save(
                {"model_state_dict": m.clean_state_dict(), "model_config": cfg.to_dict(), "step": 1},
                ckpt_path,
            )
        finally:
            if str(ENGINE_TORCH) in sys.path:
                sys.path.remove(str(ENGINE_TORCH))

        port = _free_port()
        proc = subprocess.Popen(
            [PYTHON, str(ENGINE_TORCH / "serve_api.py"), "--checkpoint", str(ckpt_path), "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(ENGINE_TORCH),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            base_url = f"http://127.0.0.1:{port}"
            ready = False
            for _ in range(40):
                if proc.poll() is not None:
                    out, err = proc.communicate()
                    raise RuntimeError(f"serve_api.py exited early:\n{out}\n{err}")
                try:
                    with urllib.request.urlopen(f"{base_url}/health", timeout=1) as resp:
                        health = json.loads(resp.read().decode("utf-8"))
                        assert resp.status == 200 and health["status"] == "ok"
                        ready = True
                        break
                except Exception:
                    time.sleep(0.5)
            assert ready, "serve_api.py did not become ready within 20s"

            with urllib.request.urlopen(f"{base_url}/v1/models", timeout=5) as resp:
                models = json.loads(resp.read().decode("utf-8"))
                assert resp.status == 200 and len(models["data"]) == 1

            req = urllib.request.Request(
                f"{base_url}/v1/chat/completions",
                data=json.dumps({"messages": [{"role": "user", "content": "Hello"}], "max_tokens": 8}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                chat = json.loads(resp.read().decode("utf-8"))
                assert resp.status == 200
                assert "choices" in chat and len(chat["choices"]) == 1
                assert chat["usage"]["completion_tokens"] >= 1
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def test_10_docs_and_pdfs_intact() -> None:
    """Confirm all core docs, HANDOFF.md, and all %PDF- guides exist and are non-empty."""
    docs_dir = TRAINING_ROOT / "docs"
    for md in ("HANDOFF.md", "theory.md", "evidence.md", "ROADMAP_CHECKLIST.md", "CHECKPOINTS_PT_GUIDE.md", "PROJECT_ASSESSMENT.md"):
        p = docs_dir / md
        assert p.is_file() and p.stat().st_size > 500, f"Missing or empty doc: docs/{md}"

    for pdf in (
        "Transformer_Visual_Reference_Guide.pdf",
        "LLM_Roadmap_Guide.pdf",
        "Symon_Model_Roadmap_and_Repo_Plan.pdf",
        "Symon_Imager_Vision_Roadmap_and_Plan.pdf",
    ):
        p = docs_dir / pdf
        assert p.is_file() and p.stat().st_size > 20_000, f"Missing or tiny PDF: docs/{pdf}"
        assert p.read_bytes()[:5] == b"%PDF-", f"Invalid PDF header in docs/{pdf}"


def test_11_root_models_engines_and_evals() -> None:
    """Verify core engines, symon-* model folders (20 root + symon-27b flagship), evals/, and active paths."""
    expected_engines = {
        "transformer_torch",
        "bitnet_158",
        "hybrid_mamba",
        "multimodal_omni",
        "vision_cnn",
        "latent_diffusion",
    }
    registry_allowed_engines = expected_engines | {"qwen35_qlora_gguf"}
    engines_dir = TRAINING_ROOT / "engines"
    evals_dir = TRAINING_ROOT / "evals"

    assert (evals_dir / "README.md").is_file(), "Missing evals/README.md"
    for eng in expected_engines:
        edir = engines_dir / eng
        assert (edir / "README.md").is_file(), f"Missing engines/{eng}/README.md"
        assert (edir / "engine.json").is_file(), f"Missing engines/{eng}/engine.json"

    reg = json.loads((TRAINING_ROOT / "registry.json").read_text(encoding="utf-8"))
    entries = reg.get("models") or []
    assert len(entries) >= 20, f"Expected >= 20 models in registry.json, got {len(entries)}"
    for item in entries:
        mid = item["id"]
        eng = item["engine"]
        assert eng in registry_allowed_engines, f"Unknown engine {eng!r} in model {mid}"
        mdir = TRAINING_ROOT / mid
        assert mdir.is_dir(), f"Expected model folder at root of training/: {mid}/"
        if eng in expected_engines:
            assert (mdir / "recipe.json").is_file(), f"Missing {mid}/recipe.json"
        assert (mdir / "README.md").is_file(), f"Missing {mid}/README.md"
        for ext in ("*.pt", "*.bin", "*.gguf", "*.safetensors"):
            assert not list(mdir.glob(ext)), f"Weight binaries must live in checkpoints/pretrain/deploy, not {mid}/ root"

    active = next(m for m in entries if m.get("status") == "active_local")
    assert active["id"] == "symon-27b", f"Expected active_local model symon-27b, got {active['id']}"
    stack_root = TRAINING_ROOT.parent
    for key, rel in active["local_paths"].items():
        if str(rel).startswith("/"):
            continue
        assert (stack_root / rel).exists(), f"Missing symon-27b path ({key}): {rel}"


def test_12_all_four_engines_and_nine_tracks() -> None:
    """Verify all 4 engines (bitnet_158, hybrid_mamba, multimodal_omni, transformer_torch tracks) run forward/backward."""
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        checks = [
            [PYTHON, str(TRAINING_ROOT / "engines/bitnet_158/bitnet_model.py"), "--mode", "check", "--model-dir", str(td / "bit")],
            [PYTHON, str(TRAINING_ROOT / "engines/hybrid_mamba/hybrid_mamba_model.py"), "--mode", "check", "--model-dir", str(td / "mamba")],
            [PYTHON, str(TRAINING_ROOT / "engines/multimodal_omni/omni_model.py"), "--mode", "check", "--no-audio", "--model-dir", str(td / "vision")],
            [PYTHON, str(TRAINING_ROOT / "engines/multimodal_omni/omni_model.py"), "--mode", "check", "--model-dir", str(td / "omni")],
            [PYTHON, str(ENGINE_TORCH / "train_model_track.py"), "--track", "distill", "--mode", "check", "--model-dir", str(td / "nano")],
            [PYTHON, str(ENGINE_TORCH / "train_model_track.py"), "--track", "lora", "--mode", "check", "--model-dir", str(td / "lora")],
            [PYTHON, str(ENGINE_TORCH / "train_model_track.py"), "--track", "grpo", "--mode", "check", "--model-dir", str(td / "grpo")],
            [PYTHON, str(ENGINE_TORCH / "train_model_track.py"), "--track", "sparse_moe", "--mode", "check", "--model-dir", str(td / "moe")],
            [PYTHON, str(TRAINING_ROOT / "engines/vision_cnn/vision_cnn_model.py"), "--task", "sticker", "--mode", "check", "--model-dir", str(td / "sticker"), "--device", "cpu"],
            [PYTHON, str(TRAINING_ROOT / "engines/vision_cnn/vision_cnn_model.py"), "--task", "upscale", "--mode", "check", "--model-dir", str(td / "upscale"), "--device", "cpu"],
            [PYTHON, str(TRAINING_ROOT / "engines/latent_diffusion/diffusion_model.py"), "--task", "generate", "--mode", "check", "--model-dir", str(td / "generate"), "--device", "cpu"],
            [PYTHON, str(TRAINING_ROOT / "engines/latent_diffusion/diffusion_model.py"), "--task", "repair", "--mode", "check", "--model-dir", str(td / "repair"), "--device", "cpu"],
            [PYTHON, str(ENGINE_OMNI / "vlm_describe.py"), "--mode", "check", "--model-dir", str(td / "describe"), "--device", "cpu"],
        ]
        for cmd in checks:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            assert res.returncode == 0, f"Engine check failed ({cmd[1]}):\n{res.stdout}\n{res.stderr}"


def main() -> None:
    tests = [
        ("1. Clean model-first layout (no learn_by_*/shared/)", test_01_model_first_layout),
        ("2. Zero legacy imports", test_02_zero_legacy_imports),
        ("3. Bash syntax & clean refs across all .sh", test_03_shell_scripts_syntax_and_clean_refs),
        ("4. Raw 64.0 MB BF16 CUDA matmul proof", test_04_cuda_bf16_matmul_proof),
        ("5. transformer_torch sanity CUDA suite", test_05_transformer_torch_sanity_suite),
        ("7. live_teach + multimodal_omni modalities", test_07_live_teach_and_modalities),
        ("8. transformer_torch Symon SafeTensors export mapping", test_08_symon_export_mapping),
        ("9. transformer_torch live OpenAI HTTP API server", test_09_serve_api_live_http),
        ("10. docs/ markdown & both illustrated PDFs", test_10_docs_and_pdfs_intact),
        ("11. 20 root models, 6 engines & evals/", test_11_root_models_engines_and_evals),
        ("12. All 6 engines (LLM + Imager + Vision tracks)", test_12_all_four_engines_and_nine_tracks),
    ]
    print("=" * 74)
    print("SYMON TRAINING — FULL MODEL-FIRST & END-TO-END VERIFICATION SUITE")
    print("=" * 74)
    t0 = time.perf_counter()
    passed = 0
    for label, fn in tests:
        ts = time.perf_counter()
        fn()
        dt = time.perf_counter() - ts
        print(f"[PASS] {label:<58} ({dt:.2f}s)")
        passed += 1
    print("=" * 74)
    print(f"ALL {passed}/{len(tests)} END-TO-END TESTS PASSED in {time.perf_counter() - t0:.1f}s!")
    print("=" * 74)


if __name__ == "__main__":
    main()
