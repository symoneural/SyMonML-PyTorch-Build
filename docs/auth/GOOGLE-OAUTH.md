# SyMoNeuRaL Google OAuth 2.0 / OpenID Connect (PKCE S256)

SyMoNeuRaL supports industry-standard **Sign in with Google** (OAuth 2.1 / RFC 7636 PKCE S256 + OpenID Connect Core 1.0) across Web, `SyMoNeuRaL` iOS, and `SymonControl` iOS.

## Endpoints

| Route | Purpose |
| :--- | :--- |
| `GET /api/auth/oauth/providers` | Non-secret provider discovery (`google` + `github`) |
| `GET /api/auth/google/start` | Starts PKCE S256 + CSRF-bound Google OAuth sign-in (`openid email profile`) |
| `GET /api/auth/google/callback` | Exchanges code + PKCE verifier, enforces `email_verified: true`, binds immutable `sub`, sets session cookie or native iOS exchange code |
| `POST /api/auth/oauth/exchange` | Exchanges single-use 120s native Apple `ASWebAuthenticationSession` code for a 7-day session |
| `PUT /api/admin/auth-integrations/google` | Owner-only live hot-reload save to `~/.config/symon/google_oauth.env` (`chmod 600`, zero restart) |

## Setup (No Shell Scripts Needed)

1. Open **Administration -> Settings** (`https://symoneural.com/administration/settings/`).
2. Click **Open Google Cloud Credentials** (`https://console.cloud.google.com/apis/credentials`) -> **Create Credentials -> OAuth client ID -> Web application**.
3. Copy **Authorized JavaScript origin** (`https://symoneural.com`) and **Authorized redirect URI** (`https://symoneural.com/api/auth/google/callback`) using the one-tap **Copy** buttons.
4. Paste the **Client ID** and **Client Secret** into the Google Sign-In card and click **Save & Activate Google Sign-In** (takes effect immediately with zero restart).
