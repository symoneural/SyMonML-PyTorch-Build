---
name: local-ai-inference
description: >-
  Run and profile CUDA sm_120a GGUF inference over native stdio (`symon-stdio`), AF_UNIX sockets, and llama-server.
license: SymonSaysLLC Proprietary License 1.0
---

# local-ai-inference

## Permissions Required
- **Classification:** Class A (local GPU/CPU)

## Verified SymonStack References
- `engine/cpp/build/bin/llama-server`
- `engine/cpp/build/bin/symon-stdio`
- `engine/api/hooks/cpp_openweight.py`

## Procedure
1. Route local API calls over hybrid `uds` + `stdio` rather than adding extra TCP proxy layers (`docs/STDIO-VS-HTTP-BENCHMARK.md`).
2. Enforce per-tier `reasoning_budget_tokens`, `StreamingStopGuard` tag sanitization, and queue concurrency guards (`queue_guard.py`).
3. Never saturate or evict live production `Symon 27B` without explicit commissioning approval.

## Verification Step
```bash
/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/tests/test_chat_stop_and_no_guest.py
```
