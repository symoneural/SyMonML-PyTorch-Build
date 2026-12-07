# Checklist — Track 9 · GRPO Verifiable-Reward Reasoning RL

Recommended Final Checkpoint: `learn_by_code/reasoning_grpo_322m/checkpoints/best.pt` (`+15%` verifier `pass@1`)

- [ ] Prepare `5k–10k` verifiable math/logic problems + 500-problem eval set in `data/`
- [ ] Build & unit-test deterministic `<think>/<answer>` Python reward verifier
- [ ] Measure baseline `pass@1` before RL, then run GRPO (`G=4–8` KV-cached rollouts, `beta_kl=0.04`)
- [ ] Confirm `≥ +15%` relative `pass@1` improvement & save `checkpoints/best.pt`
