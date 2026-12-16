# Symon-Coder Ladder (`symon-coder-a` -> `symon-14b-coder`)

> **Owner:** SymonSaysLLC (`SymonSaysLLC Proprietary License 1.0`, `external_base_weights = false`)  
> **Architecture:** `SymonForCausalLM` (`general.architecture = "symon"`)  
> **Ladder Spec:** [`ladder.json`](ladder.json) · **Unified Engine:** [`run_coder_rung.py`](run_coder_rung.py)

Every Symon-Coder rung below is 100% first-party (zero third-party base weights) and scripted end-to-end under [`scripts/training/symon-14b-coder-ladder/`](../../scripts/training/symon-14b-coder-ladder/run_rung.sh):

| Rung | ID | Exact Params | Context / Geometry | Hardware Tier | Script |
| :-: | :--- | ---: | :--- | :--- | :--- |
| **A** | `symon-coder-a` | `322,097,152` | `24L d=1024 16Q/4KV d_ff=2816 ctx=4K` | `1x RTX 5070 Ti (16 GiB)` **(LIVE)** | `bash scripts/training/symon-14b-coder-ladder/run_coder_a.sh` |
| **B** | `symon-coder-b` | `322,097,152` | `24L d=1024` (Inits from A; `<fim_*>` + Python unit-test GRPO RL) | `1x RTX 5070 Ti (16 GiB)` **(NEXT)** | `bash scripts/training/symon-14b-coder-ladder/run_coder_b.sh` |
| **C** | `symon-coder-c` | `559,917,824` | `28L d=1280 20Q/4KV d_ff=3584 ctx=4K` (Scratch Dense + FIM + RL) | `1x RTX 5070 Ti (16 GiB)` | `bash scripts/training/symon-14b-coder-ladder/run_coder_c.sh` |
| **D** | `symon-coder-d` | `1,161,910,016` | `32L d=1792 28Q/4KV d_ff=4864 ctx=8K` (Scratch + 94 GiB RAM CPU AdamW) | `1x RTX 5070 Ti + 94 GiB RAM` | `bash scripts/training/symon-14b-coder-ladder/run_coder_d.sh` |
| **E** | `symon-coder-e` | `2,960,151,040` | `40L d=2560 20Q/4KV d_ff=7168 ctx=16K` (FSDP scratch + FIM + RL) | `2-4x 48GB` or `1-2x H100` (Serves Q4 on 5070 Ti) | `bash scripts/training/symon-14b-coder-ladder/run_coder_e.sh` |
| **F** | `symon-coder-f` | `6,925,628,416` | `36L d=4096 32Q/8KV d_ff=11776 ctx=32K` (8xH100 FSDP) | `8x H100 80GB` (Serves Q4 on 5070 Ti) | `bash scripts/training/symon-14b-coder-ladder/run_coder_f.sh` |
| **G** | `symon-14b-coder` | `14,036,354,048` | `48L d=5120 40Q/8KV d_ff=14592 ctx=32K` (Multi-node FSDP Flagship Code FIM + RL) | `Multi-node H100 cluster` (Serves Q4 on 5070 Ti) | `bash scripts/training/symon-14b-coder-ladder/run_symon_14b_coder.sh` |

## Quick Commands
- Verify all 7 rungs offline/meta + unit-test verifier: `bash scripts/symon_model_ops.sh symon-14b-coder train check`
- Launch Rungs B -> C -> D automatically on RTX 5070 Ti: `systemd-run --user --scope .venv/bin/python scripts/symon_watchdog.py --pipeline coder_ladder_local_v1`
- Cluster launch for E/F/`symon-14b-coder`: `torchrun --nnodes=<N> --nproc_per_node=8 training/symon-14b-coder/run_coder_rung.py --rung symon-14b-coder --mode train`
