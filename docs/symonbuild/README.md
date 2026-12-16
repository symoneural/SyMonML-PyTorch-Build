# SymonBuild — OpenEmbedded / BitBake Capability Inspector & R2 Cooker Guard

**Provenance:** Integrated into `SymonStack` from `SyMoNSaYsLLC/SymonSayDistribute@symonbuild` (`113c18724e9f3352257209c2b11cab05e0d14cda`).  
**License:** `LicenseRef-SymonSaysLLC-Proprietary-1.0` (Python stdlib + FastAPI; zero copyleft code linked or executed).

## Architecture & Permanent Ownership

| Layer | Path | Responsibility |
| :--- | :--- | :--- |
| **L5 Domain Core** | [`engine/app/symonbuild/cooker.py`](../../engine/app/symonbuild/cooker.py) | Pure stdlib read-only inspector (`bitbakes`, `devtools`, `configs`, `layers`, `cooker_live`, `buildable`) returning structured `evidence` on every response. |
| **L3 HTTP Router** | [`engine/api/routes/symonbuild.py`](../../engine/api/routes/symonbuild.py) | 7 FastAPI routes under `/api/symonbuild/*` mounted in [`engine/api/routes/apps.py`](../../engine/api/routes/apps.py) plus standalone app factory (`create_standalone_app()`). |
| **L8 CLI & Hub** | [`scripts/symonbuild.py`](../../scripts/symonbuild.py), [`Makefile`](../../Makefile) | CLI subcommands (`status`, `cooker-live`, `bitbakes`, `devtools`, `configs`, `layers`, `buildable`, `serve`) and `make symonbuild` / `make symonbuild-cooker-live`. |
| **L8 Verification** | [`tests/apps/test_symonbuild.py`](../../tests/apps/test_symonbuild.py) | Structural AST invariants (never starts a build, never uses `pgrep`/`pkill`, only `df`/`git` with timeouts), hermetic fixtures, mounted admin auth, standalone auth, and CLI checks. |

## Core Safety Invariants

1. **Read-Only — Never Starts a Cooker:** No code path invokes `bitbake` or sources `oe-init-build-env`. AST tests verify every list-headed command vector begins with `df` or `git`, every `subprocess.run` has an explicit `timeout`, and no `shell=True`, `Popen`, `os.system`, `os.exec`, or `eval(` exists.
2. **R2 Live-Cooker Guard (`cooker_live`):** Reads `/proc/<pid>/cmdline` and `/proc/<pid>/exe` directly, matching strictly on the executing program basename (`bitbake`, `bitbake-server`, `bitbake-worker`, `bitbake-hashserv`, `bitbake-prserv`, `bitbake-cookerdaemon`), never substring matching on joined command lines and never invoking `pgrep`/`pkill`. Always excludes its own PID and ancestor chain.
3. **Evidence on Every Answer:** Every public function returns an `evidence` payload naming exact roots, depth, read files, commands (`argv`), exit codes, and excluded PIDs.

## HTTP API (`/api/symonbuild/*`)

| Route | Auth (Mounted in `SymonStack`) | Purpose |
| :--- | :--- | :--- |
| `GET /api/symonbuild/health` | Public | Liveness & token-configured boolean (no host paths). |
| `GET /api/symonbuild/bitbakes` | Owner/Admin or `SYM_BUILD_TOKEN` | All discovered BitBake executors, `__version__` read from file, device, git revision, pin match, and version spread. |
| `GET /api/symonbuild/devtools` | Owner/Admin or `SYM_BUILD_TOKEN` | Presence of `devtool`, `bitbake-layers`, `oe-init-build-env`, `recipetool` (absent tools always named). |
| `GET /api/symonbuild/configs` | Owner/Admin or `SYM_BUILD_TOKEN` | Every `conf/bblayers.conf` + `local.conf`, with literal layer existence (`true`/`false`) vs unexpanded variable (`null`). |
| `GET /api/symonbuild/layers` | Owner/Admin or `SYM_BUILD_TOKEN` | All `conf/layer.conf` layers, declared `BBFILE_COLLECTIONS` name, and `ACQUIRED` vs `PRESENT` pin state. |
| `GET /api/symonbuild/cooker-live` | Owner/Admin or `SYM_BUILD_TOKEN` | Live `/proc` BitBake cooker check (`live`, `safe_to_edit_recipes`, `processes`). |
| `GET /api/symonbuild/buildable` | Owner/Admin or `SYM_BUILD_TOKEN` | 4 build preconditions (`bitbake_on_path_or_resolvable`, `config_with_every_layer_present`, `build_directory`, `oe_tooling`) with non-empty `blocked_by` whenever false. |

In standalone mode (`python3 scripts/symonbuild.py serve`, default `SYM_BUILD_HOST=127.0.0.1`, `SYM_BUILD_PORT=8828`), loopback binds require no token, while off-loopback binds require `Authorization: Bearer <SYM_BUILD_TOKEN>` (`503` if unset, `401` if invalid).

## Environment Variables & CLI

- `SYM_BUILD_ROOTS`: `:`-separated override for search roots (defaults to `SymonStack/firmware`, `~/SymonBuilds/yocto-symon-server`, `/mnt/SymonSay*`, and legacy staging roots).
- `SYM_BUILD_DEPTH`: Max walk depth (default `6`).
- `SYM_BUILD_PIN_TREE`: `:`-separated override for pin JSON directories (defaults to `/mnt/SymonSaySource` and `firmware/symon-os/pins`).
- `SYM_BUILD_TOKEN`: Optional Bearer token accepted on both mounted and standalone `/api/symonbuild/*` routes.

```bash
# Quick host capability summary
make symonbuild

# R2 pre-edit gate (exits 2 if a BitBake cooker is live)
make symonbuild-cooker-live

# Machine-readable JSON probes
.venv/bin/python scripts/symonbuild.py layers --json
.venv/bin/python scripts/symonbuild.py buildable --json

# Optional standalone daemon on loopback :8828
.venv/bin/python scripts/symonbuild.py serve --host 127.0.0.1 --port 8828
```
