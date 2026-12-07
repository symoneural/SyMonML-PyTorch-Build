# SymonModelTraining — Documentation Hub

All architecture references, verified RTX 5070 Ti lab measurements, build logs, and visual learning guides live here in `docs/`.

| Document | What It Covers |
| :--- | :--- |
| [create.md](create.md) | Step-by-step build log from Step 1A (GPU setup) through Step 1G (10.75M TinyShakespeare), Step 2A–2E (322.1M modern architecture), and Step 3B (2.36B-token FineWeb-Edu pretraining). |
| [evidence.md](evidence.md) | Every observed hardware measurement, VRAM breakdown, `mb=4/8/9/10/16` sweep, `nvidia-smi` captures, sanity tests, and FineWeb-Edu validation loss milestones through WSD cosine cooldown. |
| [theory.md](theory.md) | Core mental models (`D_MODEL`, `N_LAYERS`, `N_HEADS`, `CONTEXT_LEN`, VRAM buckets, Model ↔ Server ↔ UI wiring, RoPE, GQA, SwiGLU, WSD schedule, and checkpoint compatibility). |
| [Transformer_Visual_Reference_Guide.md](Transformer_Visual_Reference_Guide.md) | Plain-English visual guide & complete 56-entry Master Index (`Tech Name | Common Name | Function | Variable | Value`). |
| [build_visual_guide_pdf.py](build_visual_guide_pdf.py) | Regenerates `docs/Transformer_Visual_Reference_Guide.pdf` with live charts pulled straight from `step2/fineweb_322m.log` (`python3 docs/build_visual_guide_pdf.py`). |

See also [../TrainingScripts/README.md](../TrainingScripts/README.md) for all ready-to-run `.sh` training and preflight launchers.
