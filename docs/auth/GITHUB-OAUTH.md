# GitHub OAuth 2.0 Sign-In (`SyMoNeuRaL` Web, iOS & `SymonControl`)

Standard OAuth 2.0 sign-in using GitHub's official OAuth App endpoints with minimal scopes (`read:user user:email`), verified-email matching, and zero secrets in browser code or Git.

## 1. Register the GitHub OAuth App (One-Time)

In GitHub → **Settings → Developer settings → OAuth Apps → New OAuth App**:
- **Application name:** `SyMoNeuRaL`
- **Homepage URL:** `https://symoneural.com`
- **Authorization callback URL:** `https://symoneural.com/api/auth/github/callback`

Copy the **Client ID** and generate a **Client Secret**.

## 2. Configure Server Runtime Secret (`chmod 600`, Outside Git)

Create `~/.config/symon/github_oauth.env` on the server (loaded automatically by `scripts/start_stack.sh` and `systemd/symonstack.service`):

```bash
install -d -m 700 ~/.config/symon
cat > ~/.config/symon/github_oauth.env <<'EOF'
SYMON_GITHUB_OAUTH_CLIENT_ID=<your-github-client-id>
SYMON_GITHUB_OAUTH_CLIENT_SECRET=<your-github-client-secret>
SYMON_GITHUB_OWNER_LOGINS=<your-github-username>
SYMON_PUBLIC_BASE_URL=https://symoneural.com
EOF
chmod 600 ~/.config/symon/github_oauth.env
```

- `SYMON_GITHUB_OWNER_LOGINS` maps your GitHub username directly to your primary active `owner` account (`gmcdonald@symoneural.com`) even if your GitHub primary email is a Gmail address.
- All other users match strictly by **GitHub-verified email** (`verified: true`) or auto-provision as `customer` accounts with a 0-token wallet.

## 3. Endpoints & Security Contract

| Endpoint | Purpose |
| :--- | :--- |
| `GET /api/auth/oauth/providers` | Public non-secret provider availability (`enabled`, `start_url`, `callback_path`). |
| `GET /api/auth/github/start` | Starts OAuth flow (`read:user user:email`), sets `HttpOnly; SameSite=Lax` nonce cookie + single-use DB state hash. |
| `GET /api/auth/github/callback` | Validates state + nonce atomically, exchanges code server-side, resolves/provisions user, clears any prior login lockout, and sets 7-day `symon_session` cookie (or issues 120s single-use code for `symoncontrol://oauth/callback`). |
| `POST /api/auth/oauth/exchange` | Exchanges single-use 120s code from `ASWebAuthenticationSession` (`SymonControl` iOS) for a session cookie. |
| `GET /api/auth/oauth/identities` | Lists linked providers for the signed-in user. |
| `DELETE /api/auth/oauth/identities/{provider}` | Unlinks a provider (refuses to unlink if the account has no password or alternate sign-in method). |

## 4. Client Support

- **Web UI (`/symonchat/`, `/administration/`):** Automatically displays **Continue with GitHub** once configured (`AuthOAuthControls.jsx`), plus Show/Hide toggles on password inputs.
- **`SyMoNeuRaL` iOS App:** Inherits the Web UI button directly inside `SiteWebView` (same-tab OAuth completes in the persistent cookie jar).
- **`SymonControl` iOS App:** Native **Continue with GitHub** button via `ASWebAuthenticationSession` (`symoncontrol://oauth/callback`) → `POST /api/auth/oauth/exchange` → automatic mobile Bearer token minting.
