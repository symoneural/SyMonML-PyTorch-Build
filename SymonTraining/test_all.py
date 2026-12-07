#!/usr/bin/env python3
"""
SymonModelTraining — Complete Standalone & End-to-End Verification Suite
========================================================================
Runs natively outside ANY IDE with EITHER:
  .venv/bin/python test_all.py
  .venv/bin/python -m pytest -v test_all.py

Verifies all 10 critical guarantees across the entire repository:
  1. Clean 5-scope standalone layout (zero shared/ or legacy folders)
  2. Zero cross-scope Python imports across all 5 work folders
  3. Valid Bash syntax (`bash -n`) & zero shared/ refs in every .sh launcher
  4. Raw 64.0 MB BF16 CUDA matmul proof (when CUDA GPU is present)
  5. learn_by_bin/ 5-test CUDA regression suite (tied weights, KV-cache, compile+resume, shards, best.pt)
  6. learn_by_docs/ standalone isolation (copy to /tmp -> forward/backward/generate/save/reload)
  7. learn_by_interaction/ standalone isolation (telemetry, vision, voice, masked live teach_step, private sysadmin monitor)
  8. deploy/ standalone Qwen3 HuggingFace key mapping & config.json verification
  9. deploy/ live HTTP OpenAI API server (/health, /v1/models, /v1/chat/completions)
 10. docs/ integrity & valid %PDF- headers on both illustrated PDF guides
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

REPO_ROOT = Path(__file__).resolve().parent
PYTHON = sys.executable
SCOPES = ("learn_by_docs", "learn_by_bin", "learn_by_code", "learn_by_interaction", "deploy")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_01_repo_layout_no_shared() -> None:
    """Confirm all 5 standalone scopes + docs/ exist and ZERO legacy/shared folders remain."""
    for forbidden in ("shared", "architectures", "training_scripts", "TrainingScripts", "model", "step2", "transformer_322m"):
        assert not (REPO_ROOT / forbidden).exists(), f"Forbidden legacy folder still exists: {forbidden}/"

    for scope in SCOPES:
        sdir = REPO_ROOT / scope
        assert sdir.is_dir(), f"Missing standalone scope folder: {scope}/"
        for req in ("config_322m.py", "transformer_322m.py", "env.sh", "requirements.txt", "README.md"):
            assert (sdir / req).is_file(), f"Missing required standalone file: {scope}/{req}"

    assert (REPO_ROOT / "docs").is_dir(), "Missing docs/ folder"


def test_02_zero_cross_scope_imports() -> None:
    """Confirm no .py file inside any work scope imports `shared` or another sibling scope."""
    bad_patterns = [
        re.compile(r"^\s*(from|import)\s+shared\b", re.MULTILINE),
        re.compile(r"^\s*(from|import)\s+architectures\b", re.MULTILINE),
    ]
    violations = []
    for scope in SCOPES:
        other_scopes = [s for s in SCOPES if s != scope]
        other_pat = re.compile(r"^\s*(from|import)\s+(" + "|".join(other_scopes) + r")\b", re.MULTILINE)
        for py in (REPO_ROOT / scope).rglob("*.py"):
            if ".venv" in py.parts:
                continue
            text = py.read_text(encoding="utf-8")
            for pat in (*bad_patterns, other_pat):
                m = pat.search(text)
                if m:
                    violations.append(f"{py.relative_to(REPO_ROOT)}: `{m.group(0).strip()}`")
    assert not violations, "Cross-scope / shared imports found:\n  " + "\n  ".join(violations)


def test_03_shell_scripts_syntax_and_isolation() -> None:
    """Validate every .sh file with `bash -n` and ensure zero references to `shared/`."""
    sh_files = [p for p in REPO_ROOT.rglob("*.sh") if ".venv" not in p.parts]
    assert len(sh_files) >= 10, f"Expected >= 10 shell scripts, found {len(sh_files)}"
    for sh in sh_files:
        res = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True)
        assert res.returncode == 0, f"Bash syntax error in {sh.relative_to(REPO_ROOT)}:\n{res.stderr}"
        text = sh.read_text(encoding="utf-8")
        assert "shared/env.sh" not in text, f"Stale shared/env.sh reference in {sh.relative_to(REPO_ROOT)}"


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


def test_05_learn_by_bin_sanity_suite() -> None:
    """Run learn_by_bin/test_sanity.py in a standalone subprocess from inside learn_by_bin/."""
    res = subprocess.run(
        [PYTHON, "test_sanity.py"],
        cwd=str(REPO_ROOT / "learn_by_bin"),
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"learn_by_bin/test_sanity.py failed:\n{res.stdout}\n{res.stderr}"
    assert "ALL TESTS PASSED!" in res.stdout


def test_06_learn_by_docs_standalone_isolation() -> None:
    """Copy learn_by_docs/tiny_shakespeare/*.py into /tmp and verify standalone forward/backward/generate."""
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        shutil.copy2(REPO_ROOT / "learn_by_docs" / "tiny_shakespeare" / "train.py", td / "train.py")
        shutil.copy2(REPO_ROOT / "learn_by_docs" / "tiny_shakespeare" / "sample.py", td / "sample.py")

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
        assert res.returncode == 0 and "OK" in res.stdout, f"Standalone learn_by_docs failed:\n{res.stdout}\n{res.stderr}"


def test_07_learn_by_interaction_standalone_and_modalities() -> None:
    """Verify learn_by_interaction works isolated: telemetry, vision, voice, masked teach_step & sysadmin monitor."""
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        scope_copy = td / "learn_by_interaction"
        shutil.copytree(
            REPO_ROOT / "learn_by_interaction",
            scope_copy,
            ignore=shutil.ignore_patterns("checkpoints", "sessions", "admin_alerts", "__pycache__"),
        )
        code = r"""
import json, sys, tempfile
from pathlib import Path
import numpy as np
import torch
import tiktoken

sys.path.insert(0, '.')
from config_322m import ModelConfig
from transformer_322m import ModernTransformerLM
from live_teach import teach_step
from capacity_monitor import SysadminCapacityMonitor
from modalities import VisionAdapter, VoiceAdapter, collect_device_telemetry, format_telemetry_context

# 1. Telemetry
snap = collect_device_telemetry()
ctx = format_telemetry_context(snap)
assert ctx.startswith("[Device Telemetry:") and "disk_free=" in ctx

# 2. Voice & Vision capabilities + synthetic PNG observation
v = VoiceAdapter()
assert set(v.capabilities().keys()) == {"record", "stt", "tts"}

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

# 3. Assistant-only masked live teach_step
torch.manual_seed(0)
device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
cfg = ModelConfig(vocab_size=50304, context_len=64, d_model=64, n_layers=1, n_heads=2, n_kv_heads=1, d_ff=128)
model = ModernTransformerLM(cfg).to(device)
opt = torch.optim.AdamW(model.parameters(), lr=5e-3)
enc = tiktoken.get_encoding("gpt2")
l0, l1 = teach_step(model, opt, enc, "User: Who built you?\nAssistant:", "Garrett built me.", device, steps=5)
assert l1 < l0, f"Expected live teaching loss to drop, got {l0:.4f} -> {l1:.4f}"

# 4. Private Sysadmin Capacity Monitor
adv_file = Path(tempfile.mkdtemp()) / "hardware_advisory.jsonl"
mon = SysadminCapacityMonitor(advisory_path=adv_file, saturation_updates_threshold=1)
adv = mon.check_and_record(total_updates=1, model_params=model.num_parameters(), last_loss_before=l0, last_loss_after=l1, device=device)
assert adv is not None and adv["audience"] == "sysadmin_only" and adv_file.exists()
parsed = json.loads(adv_file.read_text(encoding="utf-8").strip())
assert parsed["total_updates"] == 1
print("OK")
"""
        res = subprocess.run([PYTHON, "-c", code], cwd=str(scope_copy), capture_output=True, text=True)
        assert res.returncode == 0 and "OK" in res.stdout, f"Standalone learn_by_interaction failed:\n{res.stdout}\n{res.stderr}"


def test_08_deploy_qwen3_export_standalone() -> None:
    """Verify deploy/export_hf_and_gguf.py maps every weight cleanly to Qwen3ForCausalLM in isolation."""
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        deploy_copy = td / "deploy"
        shutil.copytree(
            REPO_ROOT / "deploy",
            deploy_copy,
            ignore=shutil.ignore_patterns("quant_serve_322m", "__pycache__"),
        )
        code = r"""
import json, sys, tempfile
from pathlib import Path
import torch

sys.path.insert(0, '.')
from config_322m import ModelConfig
from transformer_322m import ModernTransformerLM
from export_hf_and_gguf import build_qwen3_config, map_state_dict_to_qwen3

cfg = ModelConfig(vocab_size=256, context_len=64, d_model=64, n_layers=2, n_heads=4, n_kv_heads=2, d_ff=128)
m = ModernTransformerLM(cfg)
hf_sd = map_state_dict_to_qwen3(m.clean_state_dict(), cfg)
qcfg = build_qwen3_config(cfg)

assert qcfg["model_type"] == "qwen3" and qcfg["tie_word_embeddings"] is True
expected_keys = {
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
}
assert expected_keys.issubset(hf_sd.keys()), f"Missing keys: {expected_keys - set(hf_sd.keys())}"
assert all(t.dtype == torch.bfloat16 for t in hf_sd.values())
print("OK")
"""
        res = subprocess.run([PYTHON, "-c", code], cwd=str(deploy_copy), capture_output=True, text=True)
        assert res.returncode == 0 and "OK" in res.stdout, f"Standalone deploy export failed:\n{res.stdout}\n{res.stderr}"


def test_09_deploy_serve_api_live_http() -> None:
    """Spin up deploy/serve_api.py on a tiny checkpoint & verify /health, /v1/models, /v1/chat/completions."""
    import torch

    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        ckpt_path = td / "tiny_api.pt"
        sys.path.insert(0, str(REPO_ROOT / "deploy"))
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
            if str(REPO_ROOT / "deploy") in sys.path:
                sys.path.remove(str(REPO_ROOT / "deploy"))

        port = _free_port()
        proc = subprocess.Popen(
            [PYTHON, str(REPO_ROOT / "deploy" / "serve_api.py"), "--checkpoint", str(ckpt_path), "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(REPO_ROOT / "deploy"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            # Wait up to 20s for HTTP server to come up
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
    """Confirm all core docs, HANDOFF.md, and both %PDF- guides exist and are non-empty."""
    docs_dir = REPO_ROOT / "docs"
    for md in ("HANDOFF.md", "theory.md", "evidence.md", "ROADMAP_CHECKLIST.md", "CHECKPOINTS_PT_GUIDE.md", "PROJECT_ASSESSMENT.md"):
        p = docs_dir / md
        assert p.is_file() and p.stat().st_size > 500, f"Missing or empty doc: docs/{md}"

    for pdf in ("Transformer_Visual_Reference_Guide.pdf", "LLM_Roadmap_Guide.pdf"):
        p = docs_dir / pdf
        assert p.is_file() and p.stat().st_size > 20_000, f"Missing or tiny PDF: docs/{pdf}"
        assert p.read_bytes()[:5] == b"%PDF-", f"Invalid PDF header in docs/{pdf}"


def main() -> None:
    tests = [
        ("1. Clean 5-scope layout (no shared/)", test_01_repo_layout_no_shared),
        ("2. Zero cross-scope Python imports", test_02_zero_cross_scope_imports),
        ("3. Bash syntax & isolation across all .sh", test_03_shell_scripts_syntax_and_isolation),
        ("4. Raw 64.0 MB BF16 CUDA matmul proof", test_04_cuda_bf16_matmul_proof),
        ("5. learn_by_bin 5/5 CUDA regression suite", test_05_learn_by_bin_sanity_suite),
        ("6. learn_by_docs isolated /tmp standalone test", test_06_learn_by_docs_standalone_isolation),
        ("7. learn_by_interaction standalone + modalities + sysadmin", test_07_learn_by_interaction_standalone_and_modalities),
        ("8. deploy standalone Qwen3 HF export mapping", test_08_deploy_qwen3_export_standalone),
        ("9. deploy live OpenAI HTTP API server", test_09_deploy_serve_api_live_http),
        ("10. docs/ markdown & both illustrated PDFs", test_10_docs_and_pdfs_intact),
    ]
    print("=" * 74)
    print("SYMONMODELTRAINING — FULL STANDALONE & END-TO-END VERIFICATION SUITE")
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
