# Symon Portal — Existing Access, Billing, Tool, API-Key & Admin Contracts

- **Branch:** `exp/symon-portal-20261213` (branched from `main` @ `294fd2760ee9246e2dafe01ec5835fce6886f386`)
- **Purpose:** Document every existing SyMoNeuRaL public, billing, inline-tool, API-key, and admin contract **before** changing or tightening browser-portal access behavior, and isolate any backward-incompatible change behind an explicit, reviewable staged switch.

---

## 1. Existing Contracts (Preserved Unchanged by Default)

| Contract Area | Routes / Surfaces | Current Auth & Isolation Behavior | Symon Portal Invariant |
| :--- | :--- | :--- | :--- |
| **Public Website** | `/`, `/gallery/`, `/pricing/`, `/architecture/`, `/privacy/`, `/terms/`, `/health`, `/api/chat/status`, `/api/billing/packs`, `/api/ravencalc/health`, `/assets/*` | Publicly readable without session cookie. Zero internal filesystem paths or secrets exposed. | Remains public. Homepage (`/`) and navigation add a visible **Symon Portal (`/apps/`)** entry without forcing login on landing. |
| **Customer Session & Sign-In** | `/api/auth/register`, `/api/auth/login`, `/api/auth/logout`, `/api/auth/me`, `/api/auth/status`, `/symonchat/?auth=signin&next=...` | `HttpOnly`, `SameSite=Lax`, `Secure` (over HTTPS) `symon_session` cookie backed by `sessions` SQLite table; `sanitizeNextPath()` rejects open redirects and auth loops. | Reused directly by `/apps/` and `/apps/<app_id>` deep links. No parallel auth store or shared account. |
| **Billing & Token Metering** | `/api/billing/balance`, `/api/billing/packs`, `/api/billing/checkout`, `/api/billing/portal`, `/api/billing/webhook` | Authenticated customer wallet (`symon_billing.sqlite3`); atomic `token_reservations` (`hold -> settled / released`); `402` on zero balance; `409` on duplicate `idempotency_key`; Stripe webhook signature verification. | Unchanged. Listing apps on `/apps/` and authorizing gateway requests consume **0 tokens**. |
| **Inline First-Party Tools** | RavenCalc inline chat cards inside `/v1/chat/completions` & `/api/chat/stream` SSE (`symon_app_ravencalc::ravencalc_compute`, `ravencalc_plot`) | Governed by the user's SymonChat session + chat token metering. | Preserved whenever a user is authorized for SymonChat; never broken by portal catalog changes. |
| **API Keys & Bearer Tokens** | `/v1/*` (`X-Symon-Api-Key` / `Authorization: Bearer`) | Programmatic API access verified by `auth_hook` / `dependencies.py`. | **Explicitly separated from browser portal launches:** `POST /api/apps/{id}/launch` rejects `Authorization` headers (`403`), and `GET /api/apps/{id}/authorize` + Caddy gateway strip `Authorization` and `Cookie` before proxying upstream. |
| **Protected Admin & Ops Surfaces** | `/portal/*`, `/administration/*`, `/symontraining/`, `/learn/`, `/api/admin/*`, `/mcp*` | Strictly role-gated (`owner`/`admin`) server-side by Flask (`PROTECTED_MOUNTS` → `/api/auth/check`) and FastAPI admin dependencies. | Kept completely separate from customer `/apps/`. Broad admin or parent route permissions **never** auto-grant `/apps/<id>` hosted apps (`account_app_grants` requires explicit `is_public = 0` grant in `user_route_access`). |
| **Hosted Browser Apps (`/run/<id>/`)** | `GET /api/apps/catalog`, `POST /api/apps/{id}/launch`, `GET /api/apps/{id}/authorize`, Caddy `handle /run/<id>/*` | Operator-controlled `SYMON_BROWSER_POOL` JSON allowlist (loopback HTTP or private RFC1918 HTTPS literal sockets only). Every request re-verifies session + explicit `/apps/<id>` grant in one indexed SQLite read (`gateway_account`). Upstream never receives `Cookie`, `Authorization`, or client-spoofed `X-Symon-Account`; `Set-Cookie`, `Location`, and `Service-Worker-Allowed` are stripped downstream. | Fail-closed on unconfigured pool, stale pool removal, revoked grant, disabled account, cross-origin POST, or authorization-upstream outage. |

---

## 2. Backward-Incompatible Change Staged Separately (`SYMON_PORTAL_ENFORCE_LOCAL_GRANTS`)

- **Current `main` (`294fd27`) behavior for local apps (`/ravencalc/`, `/api/ravencalc/compute`, `/api/ravencalc/plot`, `/symonchat/`):**
  - Any authenticated customer with `active=1` can directly navigate to `/ravencalc/` or call `/api/ravencalc/compute` (subject to token balance and rate limit), even if an administrator has not explicitly granted the `/ravencalc` route in `user_route_access`.
  - Similarly, `POST /api/apps/ravencalc/launch` already requires an explicit `/ravencalc` grant, but direct URL/API access does not yet enforce that grant on `main`.
- **Staged Strict Enforcement (Opt-In via `SYMON_PORTAL_ENFORCE_LOCAL_GRANTS=1`):**
  - Changing direct `/ravencalc/` and `/api/ravencalc/*` (and `/symonchat/` direct route check) to require an explicit per-account grant in `user_route_access` would deny existing live customers until their accounts have explicit grants seeded/reviewed.
  - Therefore, strict server-side direct-URL and API grant enforcement for local apps (`ravencalc`, `symonchat`) is **staged cleanly in a dedicated commit behind `SYMON_PORTAL_ENFORCE_LOCAL_GRANTS=1` (default `0`)**, thoroughly tested in both modes (`0` backward-compatible default vs `1` strict Symon Portal enforcement), so the operator can audit/seed existing customer grants before flipping it on in production.

---

## 3. Maintained Components & Licenses (No Citrix / Client Install / VPN)

| Component | Role in Symon Portal | License | Notes |
| :--- | :--- | :--- | :--- |
| **Caddy** (`forward_auth` + `reverse_proxy`) | Edge TLS & per-request private browser-app gateway | Apache-2.0 | Already installed & active on host; no extra daemon or client install. |
| **Flask** (`portal/flask_app.py`) | Web entrypoint, SPA serving & UDS/stdio bridge | BSD-3-Clause | Existing SymonStack portal gateway. |
| **FastAPI / Uvicorn** (`engine/api/`) | Session auth, catalog, launch & gateway authorize API | MIT / BSD-3-Clause | Existing SymonStack backend API. |
| **React 19 + Vite** (`portal/web/`) | Responsive phone-to-desktop `/apps/` catalog & lazy-loaded apps | MIT | Existing SPA; `React.lazy` isolates `/apps/` from chat/model chunks. |
| **SQLite WAL** (`symon_auth.sqlite3`) | Authoritative per-account grants & session state | Public Domain | Single existing auth database; no parallel auth store. |

---

## 4. Physical Device Verification Checklist (iPhone Safari & Android Chrome)

Automated tests in `tests/test_symon_portal_browser.py` and `tests/test_symon_portal_e2e_matrix.py` exercise real headless Chromium across desktop (`1366×850`), tablet (`768×1024`), mobile portrait (`390×844`, `360×800`), mobile landscape (`844×390`), 200% zoom, touch dispatch, and slow 3G emulation. They do **not** replace physical iOS Safari (WebKit) or physical Android Chrome testing. Run this 5-minute physical check before promoting Symon Portal live:

1. **iPhone Safari & Android Chrome — Landing → Sign In → `/apps/`:** Open `https://symoneural.com/`, tap `Symon Portal` in top bar or bottom tab bar, sign in with Account A, confirm safe-area spacing above the home indicator and zero horizontal scroll in portrait and landscape rotation.
2. **Touch Launch & Way Back:** Tap `RavenCalc`, compute `d/dx(x^3)` with soft keyboard open (confirm input stays visible above keyboard), then tap `Symon Portal` to return cleanly to `/apps/`.
3. **Deep Link & Account Isolation:** Open `https://symoneural.com/apps/ravencalc` in a private tab signed in as Account B (without RavenCalc grant) and confirm denial banner + `Back to My apps` button.
4. **Revocation & bfcache:** Revoke a grant from `/administration/users/`, press browser Back into `/apps/`, and confirm the revoked tile disappears immediately on `pageshow` / refresh.
5. **Sign Out Hygiene:** Tap `Sign out`, press Back, and confirm zero account email or private tiles appear.

