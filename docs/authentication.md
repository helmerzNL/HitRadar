# Authentication and account security

Passkeys, password **with mandatory TOTP MFA**, and optional OpenID Connect share
the existing accounts, owner/member roles and 24-hour local browser sessions.
There is no password-only authenticated session and no email-based identity linking.

## Setup and recovery

- First owner: verify the random `HITRADAR_SETUP_CODE`, then explicitly choose a
  passkey, username/password with authenticator, or OpenID Connect. Verifying the
  key creates no account/session and launches no passkey ceremony.
  Selecting a method only enables **Next**. The next screen shows that method's
  setup controls; **Back** returns to the choice without starting authentication.
  Passkey and OIDC start only after their explicit action on the method screen.
  Back is disabled during pending TOTP enrollment; failed/expired enrollment
  returns to setup-key verification without reusing its secret.
  Password setup creates the owner only after TOTP confirmation; OIDC setup creates it only after
  a validated, browser-bound provider callback. Remove the setup code afterwards.
- Members: the owner issues the existing 24-hour invitation. The invited user can
  enroll either local method. An invitation is consumed atomically at confirmation.
- **Settings → Passkeys → Account security** manages all methods. Adding a passkey
  works after existing-passkey, password + TOTP, or fresh linked-OIDC verification.
  Password/MFA replacement, removal, OIDC linking/unlinking and login-policy changes
  require recent authentication, bound to the existing session.
- Passwords contain 12–256 characters and are stored as salted Argon2id hashes.
  Usernames contain 3–64 lowercase ASCII letters/digits/dots/underscores/hyphens,
  start with a letter/digit, and are unique; they are not profile display names.
- TOTP uses PyOTP: SHA-1, six digits, 30 seconds, with a ±1-step clock window.
  Scan the locally generated SVG QR code with your authenticator, or enter the
  secret manually. The QR uses Segno, as in DiscVault, and encodes exactly the
  displayed `otpauth` link; no external service receives the secret.
  Confirm a five-minute enrollment using the displayed secret or `otpauth` link.
  Failed confirmation consumes enrollment; start again with a new secret.
  Enrollment, login and reauthentication consume the counter atomically.
  **Wait for the next code after enrollment or another successful verification.**
- Keep at least one passkey for recovery. There are no recovery codes, email reset,
  automated account recovery. Removing password + MFA
  requires a registered passkey; unlinking OIDC requires another currently enabled
  local login method. Password/MFA replacement rotates all account sessions;
  method removal invalidates other browser sessions. Pending security-management
  flows are bound to the credential revision as well as the initiating session.

## Owner-controlled password login

`HITRADAR_PASSWORD_ENABLED=true|false` supplies the **first-run default only**.
The owner can persistently disable/re-enable password login in Account security.
Changes require the owner account, recent authentication and the configured Origin.

Disabling checks **every account**, not only the owner: each needs a registered
passkey or a self-linked identity for the currently enabled OIDC issuer, with valid,
reachable discovery and signing keys. A provider configuration without a linked
identity never counts. An unavailable provider cannot justify disabling login.
Blocked changes leave the setting unchanged and explain the remaining-method guard.

Disabling retains credentials, invalidates all pending method enrollments/OIDC flows,
and rejects password sign-in (including concurrent/in-flight requests at commit).
It does not sign out existing browser sessions. Password + TOTP **reauthentication
inside an existing session** remains available, including re-enabling login.
Changes persist across restarts and data restores; editing the environment default does
not override them. Keep a passkey: if OIDC subsequently goes offline and there is
no usable session or passkey, operator intervention in the saved configuration is
needed. A setup code cannot take over an existing owner.

## OIDC deployment

OIDC can be configured in the first-run wizard after setup-key verification, or by
the owner in Account security after fresh authentication. Enter an issuer URL,
client ID and optional write-only client secret. The UI shows the exact callback
URI. It validates client values, issuer/endpoint URLs and discovery before saving.
For an unchanged issuer/client ID, an empty or omitted secret **keeps** the stored
secret. A nonempty secret replaces it. Explicit `clear_secret: true` (the labelled
clear checkbox) removes it and selects a public client; sending both a replacement
and clear is rejected. A new configuration without a stored secret may leave it blank
for a public client. When changing issuer or client ID with a stored secret, supply
a replacement or explicitly clear it; an unrelated client's secret is never reused.
The same preservation rule applies to a preconfigured provider shown in setup.

A saved **complete snapshot** overrides all OIDC environment variables, including
`HITRADAR_OIDC_ENABLED=false`. Without a saved snapshot the variables below remain
the fallback. Existing deployments need no Compose changes; OOBE configuration
needs no OIDC environment values. Changing configuration invalidates pending flows
and account credential revisions. Changing issuer, client ID or client secret
requires usable local recovery for every affected linked account, not only the owner.
A stored password is not recovery when password login is globally disabled.
Client ID changes can change pairwise subjects; existing identities are never remapped.

Setup configuration authorization lasts five minutes, is browser-bound and
single-use, and is consumed even by failed configuration attempts. Re-enter the
setup key to retry. Both configuration and owner creation check owner absence
under a database write lock at completion; starting a flow cannot reserve ownership
or authorize configuration once another setup has completed. After setup the key
cannot read/write provider configuration; owner authentication and fresh step-up
are required for writes. Every write also checks the exact configured Origin.

| Variable | Meaning |
|---|---|
| `HITRADAR_OIDC_ENABLED` | `false` explicitly disables; `true` requires configuration. When omitted, nonempty configuration enables, otherwise disabled. |
| `HITRADAR_OIDC_ISSUER` | Exact HTTPS discovery issuer, including any trailing slash. |
| `HITRADAR_OIDC_CLIENT_ID` | Required client ID. |
| `HITRADAR_OIDC_CLIENT_SECRET` | Optional secret; empty uses a public PKCE client. Confidential clients use `client_secret_basic`. |

Register **`HITRADAR_ORIGIN/api/auth/oidc/callback`** as a GET/code redirect URI.
Request scope is only `openid`. The provider must advertise authorization-code and
PKCE S256 support. HTTP is accepted only for `localhost` development. Authorization,
token and JWKS endpoints must share the configured issuer's exact origin, have no
credentials/query/fragment, and use HTTPS (or that localhost exception).
This is a deliberate owner-controlled trust boundary: internal HTTPS issuers are permitted,
but discovery cannot introduce another host, scheme or port. No redirects, disabled
TLS checks, arbitrary callback bases or token-supplied key URLs are supported.
Backchannel requests use 5-second connect/10-second read timeouts and 1 MiB body limits.
Metadata and JWKS are fetched on demand; provider outages fail explicitly, not by
silently disabling authentication. Syntax/incomplete env configuration fails startup.
Saved configuration applies immediately; environment fallback changes need a restart.
Startup invalidates pending flows. Saved configuration is decrypted and validated
at startup, and takes precedence even over an invalid environment fallback.
If a restore removes the saved snapshot, the running resolver immediately uses and
validates the environment fallback. Restore admission checks that same candidate
configuration, never an unrelated live saved snapshot; an invalid fallback is rejected
before replacement.
After setup, both configuration reads and writes require the owner, fresh
authentication and an Origin-protected POST; normal members cannot inspect it.

Existing users self-link after fresh authentication. The sole bootstrap exception
is an explicitly setup-key-authorized first owner, with atomic owner-absence checks
at start and completion. A previously linked identity cannot claim ownership.
**No invitation registration, normal-login automatic registration, email matching
or role mapping** is allowed. Identities use the exact `(issuer, subject)` pair.
Only one identity for the configured issuer can be linked per account. Provider
tokens are exchange material, never saved or used as local sessions.

Authlib constructs authorization-code requests with PKCE S256, state and nonce.
Five-minute encrypted SQLite transactions contain the verifier/nonce/mode and the
initiating session for links; only state/browser-binding hashes are stored in clear.
Each flow has its own HttpOnly Secure SameSite=Lax binding cookie. The callback
removes its query and completes through a same-origin, Origin-protected POST,
so linking still receives the ordinary **SameSite=Strict** session cookie.
Transactions are consumed atomically before exchange, even on failed responses.
Completion rechecks the five-minute age under the final database write lock, so a
slow backchannel exchange cannot create an owner or grant step-up after expiry.

OIDC step-up forces `prompt=login` and `max_age=0`. The signed ID token must include
a finite numeric `auth_time` at or after the request start, not in the future and
less than five minutes old. Missing/stale authentication, another subject/issuer,
a changed/revoked session or a changed credential revision fails closed. A normal
OIDC session is never enough. Successful step-up authorizes one existing security
action for two minutes; return to Account security and repeat that action.

`joserfc.jwt.decode` verifies trusted JWKS signatures with the fixed RS256/ES256
allowlist. Authlib `CodeIDToken` validates issuer, audience/authorized party, expiry,
issued-at, optional not-before, nonce and access-token hash. Additional checks require
a nonempty string subject, constant-time nonce hash equality, finite numeric times and
no future issued-at beyond the **30-second clock skew**. Unknown identities fail closed.
The existing consent `next=/oauth/authorize?...` return works for all login methods;
only that local endpoint is accepted as an OIDC return destination.

## Storage, backups and operations

MFA secrets, saved provider configuration (including the client secret) and pending
flow contents are Fernet-encrypted. Set an optional
`HITRADAR_AUTH_KEY` (Fernet key), or preserve the generated **`DATA_PATH/auth.key`**.
The generated file has mode 0600 on Linux. Protect the entire data directory and
deployment environment; on Windows apply equivalent private directory ACLs.
Never rotate/delete this key without a deliberate credential migration.
Existing secrets that cannot be decrypted fail startup explicitly.

Application ZIP backups include chart data and local images only. They never include or restore
`auth.sqlite3`, `push.sqlite3`, accounts, password hashes, MFA secrets, passkeys, external identities,
credential revisions, saved provider configuration or password-login policy.
Data restores leave current users, sessions, pending flows and MCP grants/tokens untouched,
including credentials created after the backup. No new sign-in is required.
Old format-1 authentication-bearing ZIPs are rejected; create a fresh data backup after updating.
Chart-schema compatibility checks still apply.

Separate host pre-update SQLite backups retain accounts and encrypted authentication configuration
for deployment rollback; these are not portable application ZIPs. They omit transient sessions and flows.
Protect these backups and preserve the matching `auth.key` and deployment configuration **separately**.
Manual host rollback replaces authentication data and has different access-recovery requirements;
see [pre-update SQLite backups](operations.md#pre-update-sqlite-backups).

Password/MFA and OIDC credential changes and password-login policy changes update an
account security revision in the same transaction. Existing MCP OAuth authorization
codes/access/refresh grants no longer validate afterwards, even if passkeys are unchanged.
TOTP counter/sign-count updates and ordinary sign-in do not invalidate grants.

New auth writes enforce the exact configured Origin and bounded JSON bodies.
Persistent rolling ten-minute budgets allow 20 attempts per source and supplied
username and 200 globally; pending flows are capped at 100. Password checks run
off the event loop, with a dummy Argon2 hash for unknown usernames. Failures are
generic and never expose secrets, provider responses or identity claims.
Auth responses are no-store and no-referrer. Keep callback query strings and POST
bodies out of reverse-proxy access logs, telemetry and error reports.

## Verification

Focused automated checks:

```sh
uv run --locked python -m pytest -q tests/test_auth_methods.py tests/test_auth.py tests/test_oauth.py tests/test_mcp_http.py tests/test_backups.py tests/test_app.py
uv run --locked ruff check .
uv run --locked ruff format --check .
```

Tests cover real Argon2/PyOTP and signed OIDC tokens, registration/admission,
Origin/cookie enforcement, replay/concurrency/expiry, browser/session binding,
claims/signatures/algorithms, provider transport restrictions, credential encryption,
login-policy persistence/lockout guards, passkey step-up and MCP grant invalidation.
Live interoperability with an operator's real identity provider is a deployment check.
