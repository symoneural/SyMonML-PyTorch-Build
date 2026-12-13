# RavenCalc (`engine/app/ravencalc` & `/calculate/`)

RavenCalc provides exact symbolic mathematics, step-by-step derivations, and interactive plotting both standalone and natively inline inside SymonChat.

## Architectural Ownership

- **Domain Engine & API (`engine/app/ravencalc/`)**: Pure SymPy computation isolated behind `symbolic.py`, `steps.py`, `plotter.py`, and `ravencalc.py` (`OPERATIONS` registry), mounted under `/api/ravencalc/*` (`/compute`, `/plot`, `/state`) via `engine/app/ravencalc/routes.py` with auth/rate/billing enforcement.
- **Chat Integration (`engine/app/first_party_registry.py` + `portal/web/src/apps/registry.js`)**: Exposes `symon_app_ravencalc` tools (`ravencalc_compute`, `ravencalc_plot`) automatically inside SymonChat and links inline cards to `/calculate/`.
- **Web Routes (`portal/flask_app.py` + `portal/web/src/nav/destinations.js`)**:
  - Canonical standalone web URL: `https://symoneural.com/calculate/` (`/calculate` 301-redirects to `/calculate/`, preserving query strings).
  - Compatibility redirect: `/ravencalc` and `/ravencalc/` return `301` to `/calculate/` (preserving query strings).
  - Backend HTTP endpoints remain `/api/ravencalc/*`.

## Verification

```bash
PYTHONPATH=. /home/google/SymonStack/.venv/bin/python -m unittest -v \
  engine/app/ravencalc/test_ravencalc.py engine/app/ravencalc/test_ravencalc_steps.py tests/test_ravencalc_integration.py
```
