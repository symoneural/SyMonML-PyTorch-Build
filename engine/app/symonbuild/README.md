# `engine/app/symonbuild/`

Read-only OpenEmbedded / BitBake build-capability inspector and R2 live-cooker guard, integrated into `SymonStack` from `SyMoNSaYsLLC/SymonSayDistribute@symonbuild` (`113c18724e9f3352257209c2b11cab05e0d14cda`, `LicenseRef-SymonSaysLLC-Proprietary-1.0`).

- **Pure stdlib domain layer:** [`cooker.py`](cooker.py) imports zero web frameworks, never launches BitBake or sources a build environment, never uses `pgrep`/`pkill`, reads `/proc` directly for `cooker_live()`, and returns an `evidence` block on every response.
- **HTTP router:** [`../../api/routes/symonbuild.py`](../../api/routes/symonbuild.py) (mounted under `/api/symonbuild/*` in `engine/api/routes/apps.py`, plus standalone app factory on default `127.0.0.1:8828`).
- **CLI:** [`../../../scripts/symonbuild.py`](../../../scripts/symonbuild.py) (`make symonbuild`, `make symonbuild-cooker-live`).
- **Docs & tests:** [`../../../docs/symonbuild/README.md`](../../../docs/symonbuild/README.md), [`../../../tests/apps/test_symonbuild.py`](../../../tests/apps/test_symonbuild.py).
