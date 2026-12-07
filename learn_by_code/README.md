# Learn By Code (`learn_by_code/`) — Code Specialization & Verifiable-Logic RL

Scope: **Training from source code, AST structure, and deterministic Python/math verifiers** — where a machine checks every answer automatically with zero human labeling!

## Tracks Inside `learn_by_code/`

| Track | Status | What It Does | Recommended Final Checkpoint |
| :--- | :---: | :--- | :--- |
| **[`code_lora_322m/`](code_lora_322m/README.md)** | `[Planned]` | Low-rank LoRA adaptation (`r=16`, `~5 GB` VRAM) on clean Python/repo codebases (with FIM fill-in-the-middle spans) | `learn_by_code/code_lora_322m/checkpoints/adapter_best.pt` + merged `best.pt` |
| **[`reasoning_grpo_322m/`](reasoning_grpo_322m/README.md)** | `[Planned]` | **GRPO Chain-of-Thought RL** (DeepSeek-R1 style): sample `G=4–8` `<think>...</think>` solutions, grade with a deterministic Python verifier, update policy with zero critic network! | `learn_by_code/reasoning_grpo_322m/checkpoints/best.pt` (`+15%` verifier `pass@1`) |
