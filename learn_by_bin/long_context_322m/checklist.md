# Checklist — Track 6 · Long-Context Mid-Training (1k → 4k RoPE)

Recommended Final Checkpoint: `learn_by_bin/long_context_322m/checkpoints/best.pt` (`4,096` ctx, `ppl ≤ 24`)

- [ ] Confirm finished `learn_by_bin/fineweb_322m/checkpoints/best.pt` (step `18,000`)
- [ ] Filter `≥ 4,096`-token FineWeb-Edu docs (~`300M` tokens) into `data/{train,val}.bin`
- [ ] Pass 3-step VRAM preflight at `ctx=4096`, `rope_theta=100k`, `--grad-ckpt`, `mb=2` (`< 14.5 GB`)
- [ ] Mid-train `2,000` steps (`lr: 1e-4 -> 2e-5`) and pass Needle-in-a-Haystack across `1k–4k` positions
