# RavenCalc (`engine/app/ravencalc` & `/calculate/`)

RavenCalc provides exact symbolic mathematics, step-by-step derivations, and interactive plotting both standalone and natively inline inside SymonChat.

## Architectural Ownership

- **Domain Engine (`engine/app/ravencalc/`)**: Pure SymPy computation isolated behind `symbolic.py`, `steps.py`, `plotter.py`, and `ravencalc.py` (`OPERATIONS` registry). Contains zero HTTP or FastAPI transport logic.
- **API Boundary (`engine/api/routes/ravencalc.py`)**: Mounted under `/api/ravencalc/*` (`/compute`, `/plot`, `/state`) via `engine/api/routes/apps.py` with `make_ravencalc_guard(rt)` auth/rate/billing enforcement.
- **Chat Integration (`engine/app/first_party_registry.py` + `portal/web/src/apps/registry.js`)**: Exposes `symon_app_ravencalc` tools (`ravencalc_compute`, `ravencalc_plot`) automatically inside SymonChat and links inline cards to `/calculate/`.
- **Web Routes (`portal/flask_app.py` + `portal/web/src/nav/destinations.js`)**:
  - Canonical standalone web URL: `https://symoneural.com/calculate/` (`/calculate` 301-redirects to `/calculate/`).
  - Compatibility redirect: `/ravencalc` and `/ravencalc/` return `301` to `/calculate/` (preserving query strings).
  - Backend HTTP endpoints remain `/api/ravencalc/*`.

## Verification

```bash
PYTHONPATH=. /home/google/SymonStack/.venv/bin/python -m unittest -v \
  tests/apps/test_ravencalc.py tests/apps/test_ravencalc_steps.py tests/test_ravencalc_integration.py
```
