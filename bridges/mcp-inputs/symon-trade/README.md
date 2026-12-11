# symon-trade

A **handshake-verified Kalshi MCP client/server** for SyMoNeuRaL / Symon Studio.

- **Client side → Kalshi.** An async Kalshi Trade API client (RSA/Ed25519 signing,
  all read + write endpoints) wrapped in a **contract/handshake layer** that pins
  every endpoint's shape and *fails loud* when Kalshi mutates a beta endpoint —
  so you never trade on "data B" while your code thinks it's "data A".
- **Server side → `symon-trade`.** The MCP server Symon Studio connects to. It
  exposes the Kalshi surface as MCP tools. **This is a read-only release:** order
  placement/cancellation, transfers, and API-key management are not registered as
  tools at all. The verified write tools remain in the source for an explicit,
  opt-in `SYMON_TRADE_RELEASE=trading` build (writes there are still flag-gated with
  a dry-run/confirm interlock).
- **Built-in OAuth login app** that authenticates on credential entry and
  **shreds the secret on logout**, plus API-key and bearer auth as alternatives.

> ⚠️ **Kalshi's endpoints are beta and change without notice.** Kalshi's own docs
> say tracking those changes is the developer's job. That is exactly what the
> handshake layer automates — see [The handshake](#the-handshake).

---

## Why this exists

We use Kalshi data *strategically*. The failure mode that matters is silent: a
field gets renamed, a route moves, a response shape shifts, and our code keeps
running against the wrong contract. `symon-trade` turns that silent failure into
a loud, reviewable one.

---

## Architecture

```
            ┌──────────────────────── symon-trade (this repo) ───────────────────────┐
 Symon /    │                                                                         │
 Studio ──► │  server.py  (MCP server)  ──►  kalshi_client.py  ──►  Kalshi Trade API  │ ──► api.elections.kalshi.com
 (MCP       │     tools, write-gating         async httpx, retries, HTTP/2            │
  client)   │        │                              │                                 │
            │        └──► handshake.py ◄── contract.json   (pin / verify / re-pin)    │
            │        └──► auth/ (session) ──► keysigner | oauth(+oauth_app) | bearer   │
            │                                   secrets.py: shred-on-logout buffers    │
            └─────────────────────────────────────────────────────────────────────────┘
```

Layout:

```
symon_trade/
  server.py        MCP server (the "server side"): tools, lifespan, transports
  kalshi_client.py async REST client (the "client side"): shared HTTP/2, retries
  handshake.py     pin / diff / verify / per-response drift checks  ← the point
  contract.json    the pinned endpoint contract (seed = verified core)
  endpoints.py     verified-core endpoint registry (source for curated tools)
  config.py        env-driven Settings (no secrets persisted)
  secrets.py       SecureBuffer: mutable, overwrite-on-logout secret storage
  formatting.py    JSON/markdown + pagination helpers
  auth/
    base.py        AuthProvider interface
    keysigner.py   Ed25519 / RSA-PSS KALSHI-ACCESS-* signing
    oauth.py       OAuth + bearer providers (ephemeral, shredded)
    session.py     login/logout lifecycle (shreds on switch/logout)
  oauth_app.py     built-in loopback OAuth login app (auth-code + PKCE)
mcp_client.py      thin MCP client to exercise the server over stdio
scripts/
  pin_contract.py  pin the contract from the LIVE spec (run on a networked box)
  verify_contract.py  verify pin vs live spec; exit 2 on drift (CI gate)
tests/             signing, secrets, handshake, registry
```

---

## The handshake

A **contract** (`symon_trade/contract.json`) pins, per endpoint: method, path, tag,
whether auth is required, whether it's a write, and a compact snapshot of its
success-response schema (top-level fields + types + a short hash).

Workflow:

```bash
# 1) PIN once from the live spec (review what you're accepting)
python scripts/pin_contract.py                 # writes symon_trade/contract.json

# 2) VERIFY on every startup / in CI — exits 2 on drift
python scripts/verify_contract.py              # or --warn to never fail

# 3) When Kalshi changes something, the diff tells you EXACTLY what:
python scripts/pin_contract.py --diff          # show diff, don't overwrite
#    review it, then re-pin to consciously accept the change.
```

At runtime the server also does a **per-response** check: the live response's
top-level keys are compared to the pin, and a renamed/dropped/added field is
flagged. Behaviour is set by `SYMON_TRADE_HANDSHAKE`:

- `strict` — raise `HandshakeDriftError` and refuse the response (safest for
  strategic reads; nothing silently wrong gets through);
- `warn` — log the drift to stderr but return the data (default);
- `off` — no runtime checking.

Inspect the current state anytime with the `symon_trade_handshake_status` and
`symon_trade_verify_contract` tools.

> The shipped `contract.json` is the **full official pin**: Kalshi spec `3.39.0`,
> **146 endpoints**, each with a response-schema snapshot, taken straight from
> `docs.kalshi.com/openapi.yaml`. Re-pin with `scripts/pin_contract.py` after
> reviewing `scripts/pin_contract.py --diff`; CI runs `scripts/verify_contract.py`
> (exit 2 on drift).

---

## Authentication

Three providers behind one interface. All secrets live in `SecureBuffer`s and are
overwritten on logout.

| Mode | When | Works today without setup? |
|------|------|----------------------------|
| `api_key` | Ed25519/RSA key signing — recommended | ✅ yes (any Kalshi account) |
| `bearer` | you already hold a granted token | ✅ yes |
| `oauth` | built-in login app (auth-code + PKCE) | ⚠️ needs a **registered Kalshi OAuth client** |

### API-key signing (default)
Generate a key in Kalshi → Profile → API Keys. Set `KALSHI_API_KEY_ID` and point
`KALSHI_PRIVATE_KEY_PATH` at the PEM. Signing is exactly per Kalshi's spec:
`base64(sign( timestamp_ms + METHOD + path ))` over the `/trade-api/v2`-prefixed,
query-less path; Ed25519 signs directly, RSA uses PSS/SHA-256.

### Built-in OAuth login app
`symon_trade_login` with `method="oauth"` runs a local loopback **authorization-code
+ PKCE** flow: it opens your browser to Kalshi's authorize URL (you enter your
credentials **on Kalshi's page — we never see them**), captures the redirect on
`127.0.0.1`, and exchanges the code for tokens. Tokens are held in shreddable
buffers, auto-refreshed near expiry, and wiped by `symon_trade_logout`.

Fill these from your registered Kalshi OAuth application (OAuth is partner/scoped —
e.g. the `read::mcp_portfolio` scope): `KALSHI_OAUTH_CLIENT_ID`,
`KALSHI_OAUTH_AUTHORIZE_URL`, `KALSHI_OAUTH_TOKEN_URL`, `KALSHI_OAUTH_SCOPES`
(and `KALSHI_OAUTH_CLIENT_SECRET` only for a confidential client). The handshake's
`security_schemes` check flags if Kalshi changes the OAuth scheme.

### "Shred on logout" — the honest version
Secrets are kept in mutable `bytearray`s, never immutable `str`, never written to
disk or logs, and are overwritten (random then zero) on logout. **CPython cannot
*guarantee* erased memory** (GC copies, swap, core dumps), so for a hardened host
also disable swap/core dumps. We don't overclaim: "shred" = overwrite our buffer
and drop every reference immediately.

---

## Quickstart

```bash
pip install -e .            # or: pip install mcp 'httpx[http2]' cryptography pydantic pyyaml python-dotenv
cp .env.example .env        # fill in KALSHI_API_KEY_ID + KALSHI_PRIVATE_KEY_PATH

# pin the full contract from the live spec (networked machine)
python scripts/pin_contract.py

# run the server (stdio)
python -m symon_trade.server
# ...or Streamable HTTP:
python -m symon_trade.server --http --port 8000

# exercise it with the bundled client
python mcp_client.py                                   # list tools
python mcp_client.py symon_trade_get_exchange_status
python mcp_client.py symon_trade_get_markets '{"params": {"limit": 5}}'
```

Register in Symon Studio (stdio) — point it at `python -m symon_trade.server` with
this repo on `PYTHONPATH` and your `.env` loaded.

---

## Safety model

- **Read-only release (default).** With `SYMON_TRADE_RELEASE=read_only` (the
  default), the order/trade tools are **not registered at all** — they never appear
  in tool discovery and cannot be called. The generic `symon_trade_request` tool is
  a GET-only variant that additionally refuses API-key-management and transfer
  paths. This is the shipped, validated configuration.
- **Trading build (opt-in, not part of this release).** Setting
  `SYMON_TRADE_RELEASE=trading` registers the verified write tools (`create_order`,
  `cancel_order`, `cancel_all_orders`, `amend_order`, batch tools) and the full
  escape hatch. Even then they stay disabled unless `SYMON_TRADE_ENABLE_WRITES=1`,
  and each returns a dry-run preview of the exact request body until called with
  `confirm=true`. Writes are annotated `destructiveHint=true`. This path has not
  been exercised against live writes.
- Use `demo` first: `SYMON_TRADE_ENV=demo` targets `demo-api.kalshi.co`.

---

## Tools

**This read-only release registers 19 tools.** Discovery / auth / contract:
`symon_trade_login`, `symon_trade_logout`, `symon_trade_auth_status`,
`symon_trade_handshake_status`, `symon_trade_verify_contract`,
`symon_trade_list_endpoints`.

Reads: `get_exchange_status`, `get_markets`, `get_market`, `get_market_orderbook`,
`get_events`, `get_event`, `get_series_list`, `get_trades`, `get_balance`,
`get_positions`, `get_fills`, `get_orders` (each prefixed `symon_trade_`).

Escape hatch: `symon_trade_request` — **GET** any pinned endpoint
(`symon_trade_list_endpoints` shows the full 146-endpoint contract); API-key-management
and transfer paths are refused, and responses are still handshake-checked.

Writes (`create_order`, `cancel_order`, `cancel_all_orders`, `amend_order`,
`batch_create_orders`, `batch_cancel_orders`) exist in the source but are **only
registered in a `SYMON_TRADE_RELEASE=trading` build** — they are not part of this
release.

---

## Performance

- One shared `httpx.AsyncClient` (keep-alive + **HTTP/2** when `h2` is present,
  automatic fallback otherwise) reused across all calls.
- Bounded retries with exponential backoff on `429/5xx`, honoring `Retry-After`.
- Signing is per-request but cheap; the query string is correctly excluded from
  the signed path.
- `stdio` for local single-client (Studio); `--http` Streamable HTTP for
  multi-client/remote.

---

## Tests

```bash
pip install pytest
pytest -q         # signing (Ed25519 + RSA-PSS), secret shredding, handshake diff, registry
```

---

## Config reference

See [`.env.example`](./.env.example). Highlights: `SYMON_TRADE_ENV` (prod|demo),
`SYMON_TRADE_RELEASE` (read_only|trading — default read_only),
`SYMON_TRADE_AUTH_MODE` (api_key|oauth|bearer), `SYMON_TRADE_ENABLE_WRITES`
(trading build only), `SYMON_TRADE_HANDSHAKE` (strict|warn|off),
`SYMON_TRADE_HTTP2`, `KALSHI_OPENAPI_URL`.

No secrets are ever persisted by this project.
