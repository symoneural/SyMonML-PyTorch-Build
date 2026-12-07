# TrainingScripts

Ready-to-run shell launchers for every training and benchmark configuration we have run on the RTX 5070 Ti.
Every script resolves the repository root automatically (`$(dirname "$0")/..`), activates `.venv`, and forwards any extra CLI flags (`"$@"`).

> Note: The underlying Python files (`step1_tiny_transformer.py`, `step2/train.py`, `step2/model.py`) stay in their original folders so local imports and checkpoints keep working cleanly.

| Script | Purpose | Batch / Knobs | `nvidia-smi` VRAM | Throughput |
| :--- | :--- | :--- | :---: | :---: |
| `00_step2_vram_preflight.sh` | 3-step VRAM & speed preflight (`step2/model.py`) | `mb=9` (or pass `$1`: `8`, `9`, `10`) | `~13.3–14.1 GB` PyTorch | `29.6k–30.0k tok/s` |
| `01_step1_tiny_shakespeare.sh` | Step 1 Tiny Transformer (`10.75M`, TinyShakespeare) | `BATCH_SIZE=64`, `ctx=256`, `2500` steps | `~2.1 GiB` | `~830k–846k chars/s` |
| `02_step2_tinystories_smoke_100.sh` | Step 2 TinyStories 100-step smoke test (`13.1M` tok) | `mb=8 × accum=16` (`131k tok/step`) | `~14.4 GiB` | `~30,565 BPE tok/s` |
| `03_step2_tinystories_resume_2000.sh` | Step 2 TinyStories extended run (`262M` tok) | `--resume`, `2,000` steps | `~14.4 GiB` | `~30,500 BPE tok/s` |
| `04_step3_fineweb_322m_mb8_14k.sh` | Step 3B FineWeb-Edu `322M` — standard headless | `mb=8 × accum=16`, `18,000` steps | `~14.4 GiB` | `~30,500 BPE tok/s` |
| `05_step3_fineweb_322m_mb9_15k.sh` | Step 3B FineWeb-Edu `322M` — high-VRAM ceiling | `mb=9 × accum=14`, `18,000` steps | **`~15.3 GiB`** | **`~30,712 BPE tok/s`** |
| `06_step3_fineweb_322m_mb4_10k.sh` | Step 3B FineWeb-Edu `322M` — dual-monitor friendly | `mb=4 × accum=32`, `18,000` steps | `~9.8 GiB` | `~27,700 BPE tok/s` |
| `07_step3_fineweb_322m_mb16_ckpt_8k.sh` | Step 3B FineWeb-Edu `322M` — low-VRAM checkpointed | `mb=16 × accum=8`, `--grad-ckpt` | `~8.0 GiB` | `~24,400 BPE tok/s` |

## Usage Examples

```bash
# Run the 15.3 GiB FineWeb-Edu preset:
bash TrainingScripts/05_step3_fineweb_322m_mb9_15k.sh

# Run the 8.0 GiB low-VRAM preset while keeping dual monitors / other GPU apps open:
bash TrainingScripts/07_step3_fineweb_322m_mb16_ckpt_8k.sh

# Test micro_batch=10 in the 3-step VRAM preflight:
bash TrainingScripts/00_step2_vram_preflight.sh 10

# Override any flag on the fly (forwarded via "$@"):
bash TrainingScripts/05_step3_fineweb_322m_mb9_15k.sh --max-steps 20000
```
