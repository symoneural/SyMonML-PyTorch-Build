#!/usr/bin/env python3
"""
engine/training/transformer_torch/serve_api.py — Standalone Local OpenAI HTTP Proof Server
==========================================================================================
Zero extra web frameworks required (uses Python stdlib `http.server` + PyTorch).
Serves any Symon 322M `best.pt` checkpoint in BF16 (~0.65 GB VRAM) for isolated verification:
  - GET  http://127.0.0.1:8000/health
  - GET  http://127.0.0.1:8000/v1/models
  - POST http://127.0.0.1:8000/v1/chat/completions

Usage:
  .venv/bin/python engine/training/transformer_torch/serve_api.py --checkpoint training/symon-322m-instruct/pretrain/checkpoints/best.pt --port 8000
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_SCOPE_DIR = str(Path(__file__).resolve().parent)
if _SCOPE_DIR not in sys.path:
    sys.path.insert(0, _SCOPE_DIR)

import tiktoken
import torch
import torch.nn.functional as F

from config_322m import ModelConfig
from transformer_322m import ModernTransformerLM


@torch.no_grad()
def generate_text(
    model: ModernTransformerLM,
    enc: tiktoken.Encoding,
    prompt: str,
    device: torch.device,
    max_tokens: int = 160,
    temperature: float = 0.7,
    top_p: float = 0.9,
) -> tuple[str, int, int]:
    ids = enc.encode_ordinary(prompt) or [enc.eot_token]
    idx = torch.tensor([ids[-(model.cfg.context_len - 1) :]], dtype=torch.long, device=device)
    kv_caches = [None] * model.cfg.n_layers

    with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
        logits, _, kv_caches = model(idx, targets=None, kv_caches=kv_caches, start_pos=0)

    cur_pos = idx.size(1)
    out_ids: list[int] = []
    for _ in range(max_tokens):
        if cur_pos >= model.cfg.context_len:
            break
        nl = logits[:, -1, :] / max(temperature, 1e-5)
        nl[:, enc.n_vocab :] = float("-inf")
        if 0.0 < top_p < 1.0:
            s_logits, s_idx = torch.sort(nl, descending=True, dim=-1)
            cum = torch.cumsum(F.softmax(s_logits, dim=-1), dim=-1)
            rem = cum > top_p
            rem[..., 1:] = rem[..., :-1].clone()
            rem[..., 0] = False
            s_logits = s_logits.masked_fill(rem, float("-inf"))
            nl = torch.empty_like(nl).scatter_(-1, s_idx, s_logits)
        tok = torch.multinomial(F.softmax(nl, dim=-1), num_samples=1)
        tid = int(tok.item())
        if tid == enc.eot_token:
            break
        out_ids.append(tid)
        with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
            logits, _, kv_caches = model(tok, targets=None, kv_caches=kv_caches, start_pos=cur_pos)
        cur_pos += 1

    return enc.decode(out_ids), len(ids), len(out_ids)


def main() -> None:
    training_root = Path(__file__).resolve().parents[3] / "training"
    parser = argparse.ArgumentParser(description="Native OpenAI-compatible HTTP server for *.pt checkpoints")
    parser.add_argument("--checkpoint", type=Path, default=training_root / "symon-322m-instruct/pretrain/checkpoints/best.pt")
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if not args.checkpoint.exists():
        raise FileNotFoundError(f"Checkpoint not found: {args.checkpoint}")

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    enc = tiktoken.get_encoding("gpt2")

    ckpt = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    mcfg = ModelConfig.from_dict(ckpt["model_config"])
    mcfg.use_grad_checkpoint = False
    model = ModernTransformerLM(mcfg).to(dtype=torch.bfloat16)
    model.load_state_dict({k.replace("._orig_mod.", "."): v for k, v in ckpt["model_state_dict"].items()})
    model = model.to(device).eval()
    model_id = args.checkpoint.parent.parent.name or "symon-322m"

    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, payload: dict) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path == "/health":
                vram_mb = round(torch.cuda.memory_allocated() / (1024**2), 1) if device.type == "cuda" else 0.0
                self._send_json(200, {"status": "ok", "model": model_id, "device": str(device), "vram_mb": vram_mb})
            elif self.path == "/v1/models":
                self._send_json(200, {"object": "list", "data": [{"id": model_id, "object": "model"}]})
            else:
                self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path != "/v1/chat/completions":
                self._send_json(404, {"error": "use POST /v1/chat/completions"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            messages = body.get("messages", [])
            prompt = "\n".join(f"{m.get('role', 'user').title()}: {m.get('content', '')}" for m in messages) + "\nAssistant:"
            max_toks = int(body.get("max_tokens", 160))
            temp = float(body.get("temperature", 0.7))
            top_p = float(body.get("top_p", 0.9))

            t0 = time.perf_counter()
            reply, p_toks, c_toks = generate_text(model, enc, prompt, device, max_tokens=max_toks, temperature=temp, top_p=top_p)
            dt = max(time.perf_counter() - t0, 1e-6)
            self._send_json(
                200,
                {
                    "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
                    "object": "chat.completion",
                    "created": int(time.time()),
                    "model": model_id,
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": reply.strip()}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": p_toks, "completion_tokens": c_toks, "total_tokens": p_toks + c_toks, "tok_per_sec": round(c_toks / dt, 1)},
                },
            )

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    vram_mb = round(torch.cuda.memory_allocated() / (1024**2), 1) if device.type == "cuda" else 0.0
    print(f"Serving {args.checkpoint} ({model_id}) on http://{args.host}:{args.port} | VRAM={vram_mb} MB")
    print(f"Test with: curl -s http://{args.host}:{args.port}/v1/chat/completions -H 'Content-Type: application/json' -d '{{\"messages\":[{{\"role\":\"user\",\"content\":\"Why is the sky blue?\"}}]}}'")
    server.serve_forever()


if __name__ == "__main__":
    main()
