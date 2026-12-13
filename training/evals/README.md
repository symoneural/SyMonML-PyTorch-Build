# `training/evals/` — Shared Held-Out Evaluation Harness

Central evaluation anchor for comparing candidates across `training/models/*` on identical held-out suites before export or live promotion:

- **Held-out non-overlap scanner**: `scripts/verify_fresh_holdout_no_overlap.py`
- **Commercial readiness & chat held-out split**: `training/symon-322m-instruct/sft/data/repro-36k/held_out_fresh.json` and `training/docs/receipts/2026-12-09-commercial-readiness-eval.json`
- **Standalone & CUDA regression suite**: `training/test_all.py` (`make test-training`)
- **Stack & safety integration suite**: `tests/verify_stack.py` (`make test-stack`) + `make test-unit`
- **Symon 27B full-stack AI server & fine-tuning assignment**: [`symon_fullstack_ai_server_assignment.md`](symon_fullstack_ai_server_assignment.md)
