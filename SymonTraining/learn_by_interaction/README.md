# Learn By Interaction (`learn_by_interaction/`) — Human-in-the-Loop Learning

Scope: **Talk directly to your model, rate or correct its answers, and update its checkpoints live** — plus full-weight ChatML SFT and DPO preference alignment trained from your collected human interactions!

## Working Live Human-Teaching Loop + Private Sysadmin Capacity Monitor (Ready Right Now!)

Run **`.venv/bin/python -u learn_by_interaction/live_teach.py`** (or `bash learn_by_interaction/run_live_teach.sh`, `~7.5 GB` VRAM — runs cleanly in normal dual-monitor mode!):
1. Type anything (`You >>> ...`) and watch your 322M model stream its KV-cached reply.
2. Give instant feedback:
   - **`[Enter]` or `good`** → reinforces the reply & logs it
   - **`teach: <your better answer>`** → immediately runs safe low-LR (`2e-5`) BF16 gradient steps with **assistant-only loss masking** (`ignore_index=-100` on the prompt) so it learns *your* answer without forgetting general English, **AND** logs a `(prompt, chosen, rejected)` preference pair to `sessions/interactions.jsonl`!
   - **`save` / `quit`** → atomically saves updated `learn_by_interaction/checkpoints/best.pt` & `latest.pt` so it remembers what you taught it next session!
3. **Private Sysadmin Hardware Upgrade Advisor ([`capacity_monitor.py`](capacity_monitor.py)):** Silently monitors GPU VRAM pressure (`> 88%`) and interaction saturation milestones in the background — writing structured JSON advisories strictly to `learn_by_interaction/admin_alerts/hardware_advisory.jsonl` for the **system administrator** (never shown to the end user!) when it is time to expand adapters, distill into a larger base tier (e.g., `1.7B–4B`), or upgrade GPU VRAM!

## Tracks Inside `learn_by_interaction/`

| Track | Status | What It Does | Recommended Final Checkpoint |
| :--- | :---: | :--- | :--- |
| **`live_teach.py`** | **`[Ready Now]`** | Interactive talk → correct → live masked gradient step → checkpoint update + auto-builds your DPO dataset in `sessions/interactions.jsonl` | `learn_by_interaction/checkpoints/best.pt` |
| **[`sft_chat_322m/`](sft_chat_322m/README.md)** | `[Planned]` | Full-weight ChatML multi-turn Instruction SFT (`50k–100k` dialogues + assistant-only loss masking) | `learn_by_interaction/sft_chat_322m/checkpoints/best.pt` |
| **[`dpo_align_322m/`](dpo_align_322m/README.md)** | `[Planned]` | Direct Preference Optimization (`beta=0.1`, policy + frozen `615 MB` BF16 ref) trained on `(chosen, rejected)` pairs from `sessions/interactions.jsonl` & UltraFeedback | `learn_by_interaction/dpo_align_322m/checkpoints/best.pt` (`margin > +0.5`) |
