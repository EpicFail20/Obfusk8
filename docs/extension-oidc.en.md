# Option 2 of D-010: the extension's own OIDC token

> Version française : [`extension-oidc.md`](./extension-oidc.md).
> Status ("option 2" phase, 2026-10-12, D-057): **server side done and tested in the lab** (Keycloak), disabled by default
> (`ENABLE_EXTENSION_OIDC=false`). Extension side: the `oidc` strategy of the `obfusk8-extension` repository (`docs/auth-oidc.en.md`).
> **Mandatory before production** (D-045 §C point 18); still to be done at the establishment's identity provider (§6).

## 1. Principle and flow

The extension obtains **its own** access token from the identity provider, then sends it as `Authorization: Bearer <token>`,
**without** cookie. It no longer depends on a signed-in obfusk8 tab.

1. The extension generates a PKCE verifier (32 random bytes), its S256 challenge, a `state` and a `nonce`, then opens
   `chrome.identity.launchWebAuthFlow` on the provider's authorization endpoint (public client, no secret).
2. The provider authenticates the agent and redirects to `https://<extension identifier>.chromiumapp.org/`; the extension checks the
   `state`, redeems the code (with the verifier) at the token endpoint through CORS (the client's "Web origins"), checks the ID token's
   `nonce` and keeps the access token in memory (`chrome.storage.session`).
3. Every `/api/v1/` request carries `Authorization: Bearer <access token>`. Traefik (router `app-text`) calls oauth2-proxy
   (`oidc-auth`), which **verifies the token**: signature (keys published by the issuer), issuer, **audience**, expiry, `email_verified`
   (when present), allowed group (`allowed_groups`).
4. oauth2-proxy answers 202 with `X-Auth-Request-User` = the token's `sub`; Traefik replaces any client-supplied value, applies the
   per-user rate limit (key `X-Auth-Request-User`), the body cap and the gateway secret.
5. The application checks a non-empty identity (D-035), the bearer token when `EXTENSION_REQUIRE_BEARER=true` (§4), the Origin rule
   (§5), then serves the request. The audit records the `sub`, never the token.

## 2. Server configuration

`.env` variables, declared in `docker-compose.yml` and `env.*.example`:

| Variable | Default | Role |
|---|---|---|
| `ENABLE_EXTENSION_OIDC` | `false` | `true`: oauth2-proxy accepts bearer tokens (`OAUTH2_PROXY_SKIP_JWT_BEARER_TOKENS`). `false`: `Authorization` ignored, sessions only (observed: a valid token gets 401, as before the phase). |
| `EXTENSION_OIDC_ISSUER` | empty | Exact issuer (`iss` claim). HTTPS mandatory outside the lab (D-045 point 21). `true` without an issuer: oauth2-proxy does not start (observed). |
| `EXTENSION_OIDC_AUDIENCE` | empty | **Exact** audience of the tokens issued for obfusk8 (`OAUTH2_PROXY_EXTRA_JWT_ISSUERS=<issuer>=<audience>`). |
| `EXTENSION_REQUIRE_BEARER` | `false` | `true` (production): `/api/v1/` refuses any request without a bearer token (401 `bearer_required`). Requires `ENABLE_EXTENSION_OIDC=true`, otherwise the application does not start. |
| `EXTENSION_ALLOWED_AZP` | empty | Clients allowed to obtain the token (`azp`; `appid` of an Entra ID v1.0 token), comma-separated (EXT-80, D-077): a token of another client is refused by the application (403 `client_refused`), even with the right audience. Empty with a required token: startup refused. Lab: `obfusk8-extension,obfusk8-extension-test`. |

Always in place, whatever the switch: `OAUTH2_PROXY_BEARER_TOKEN_LOGIN_FALLBACK=false` (an invalid token gets 403 instead of falling back
to the cookie) and the Traefik middleware `strip-authorization`, which drops `Authorization` **before** `oidc-auth` on the web routers
(`app`, `app-upload`, `app-cancel`, `app-preview`): an extension token opens `/api/v1/` **only**, never the document flow.

**Audience, the critical point.** oauth2-proxy (v7.15.5, source code read) accepts a token whose audience is its own client id **or** the
audience of an `extra_jwt_issuers` pair. Never add a broad audience (`account`, one shared with other applications) nor
`oidc_extra_audiences`: any token issued to another application of the same issuer would be accepted. The first case (a token issued to
oauth2-proxy's client) is an accepted risk (EXT-66): only oauth2-proxy, which holds that client's secret, can obtain one.

## 3. What was proven

- **Throwaway trial** (step A; minimal OIDC issuer and oauth2-proxy v7.15.5 on an internal network): audience `obfusk8-api` → 202;
  another audience, `account`, no audience, expired, wrong signature, `alg: none`, another issuer, `email_verified=false` → 403;
  no allowed group → 401; a token with neither `sub` nor e-mail → 202 **without identity**: refused by the application (D-035, 403).
- **End to end in the lab**, real Keycloak tokens (`benchmarks/e2e/e2e_extension_oidc.py`, 40 checks, plus the `expired`,
  `require-bearer` and `ratelimit` modes):
  - client: PKCE `plain` and a request without challenge refused, another redirect URI refused, single-use code, no refresh token,
    CORS granted to the extension's origin, silent renewal (`prompt=none`) with the provider's session, `login_required` without it;
  - server: valid token served; token of **another application of the same issuer** (audience `autre-application`), the extension's ID
    token, tampered signature or payload, impostor issuer, arbitrary string → 403; expired token → 403; neither token nor cookie → 401;
    token alone on the web interface, upload, preview or cancellation: treated as anonymous;
  - identity: same `sub` for the cookie and the token (Keycloak), one rate-limit bucket (429 after the burst), audit keyed on the `sub`;
  - `EXTENSION_REQUIRE_BEARER=true`: cookie refused on the API (401), token served, web interface by cookie unchanged;
  - no token fragment in the logs of the six containers nor in the two audit logs (`benchmarks/e2e/check_tokens_not_logged.py`).

## 4. `EXTENSION_REQUIRE_BEARER`

With the cookie, any extension of the browser holding a host permission on the server could call the API as the agent (D-054). In
production the API therefore accepts the extension's token only: a request that reaches the application with `Authorization: Bearer …`
was necessarily authenticated by that token, since oauth2-proxy refuses any invalid header without falling back to the cookie. Several
`Authorization` headers: refused (oauth2-proxy verified the first one only).

## 5. Origin rule (D-054 point 6): kept

It still applies as is to token requests: POST with the `Origin` of an allowed extension, `GET /version` without `Origin` accepted.
Chrome always sends that origin from the extension: no cost, defence in depth. With `EXTENSION_REQUIRE_BEARER=true`, the real protection
against other extensions becomes that no cookie is accepted on the API. **Firefox** (D-074): the `moz-extension://<UUID>` origin is
pinned by the enterprise policy (preferences `extensions.webextensions.uuids` and `extensions.webextensions.keepUuidOnUninstall`) and listed
exactly; such an origin is accepted with a token only, whatever `EXTENSION_REQUIRE_BEARER` says (contract §8.1). At the provider, the same
client gets the Firefox redirect URI `https://<hexadecimal SHA-1 of the Gecko id>.extensions.allizom.org/` (fixed for a given id,
computed by Firefox, `identity.getRedirectURL()`) and the web origin `moz-extension://<pinned UUID>` (code redeemed through CORS, no host
permission on the provider). Lab: `keycloak/lab/obfusk8-extension-client.json` (id `obfusk8-lab@obfusk8.lab.local`). Checked on the
stack (2026-12-20): another UUID can neither redeem a code (Keycloak refuses the origin) nor use a valid token (403 `origin_refused`).

**Production redirect URI, no wildcard**: the exact URI, trailing slash included, computed from the establishment's Gecko id
(the build's `gecko.id`; fictitious example below):

```sh
printf '%s' 'obfusk8@etablissement.example' | sha1sum | cut -c1-40
# Redirect URI: https://<these 40 characters>.extensions.allizom.org/
```

```powershell
$id = 'obfusk8@etablissement.example'
-join ([Security.Cryptography.SHA1]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($id)) | ForEach-Object { $_.ToString('x2') })
```

`printf`, not `echo` (the newline would change the sum); lowercase hexadecimal. Check: `obfusk8-lab@obfusk8.lab.local` gives
`0ec2d7d6850e20579e27250dc9f70b6655a13b56` (the lab URI). Check in Firefox, extension installed: the value of
`browser.identity.getRedirectURL()` in the console of an extension page. No redirect URI contains `*` (the server's test
`app/tests/test_keycloak_lab_clients.py` for the lab).

## 6. Identity provider

### Lab Keycloak (reproducible)

```bash
keycloak/lab/apply-clients.sh   # lab stack running (lab profile)
```

The script (re)creates exactly, in the `lab` realm, the clients described by the versioned files of `keycloak/lab/`:
- `obfusk8-extension`: public, standard flow only, PKCE S256 required, exact redirect URI
  `https://glaimpfdmfkidcgalcblojmkomplcgpa.chromiumapp.org/`, "Web origins" `chrome-extension://glaimpfdmfkidcgalcblojmkomplcgpa`,
  audience `obfusk8-api` (access token only), scopes `basic`, `email`, `groups` (not `roles`, which would add `aud: account`),
  5-minute access token, **no refresh token** (D-057 point 5);
- `obfusk8-extension-test`: **a copy of `obfusk8-extension` for the extension's end-to-end tests** (lab only, never in production):
  same URIs, origins, audience and PKCE, **120-second** access token (the extension renews below 60 s left; a 60-second token would be
  born "renewable"). Its tokens are accepted with no change to the server (audience `obfusk8-api`, the only one oauth2-proxy checks;
  `azp` is `obfusk8-extension-test`). Test: `app/tests/test_keycloak_lab_clients.py`;
- `obfusk8-test-autre-application`: **test fixture**, audience `autre-application`, to prove that another application's token is
  refused. Accepted by nothing.
- **Fixtures of the audience reference** (D-076, lab only): `obfusk8-test-sans-audience`, `-audience-account`,
  `-audiences-multiples`, `-audience-proxy`, `-sans-groupe`, `-courriel-non-verifie`, `-sans-identite`: one signed token per case,
  replayed by the `tokens` mode of `benchmarks/e2e/e2e_extension_oidc.py` (expected results: D-076; two are accepted, EXT-66 and EXT-80).

oauth2-proxy's client (`anonymiseur-app`) is never modified. The admin password is read inside the container, never printed.
Lab `.env`: `ENABLE_EXTENSION_OIDC=true`, `EXTENSION_OIDC_ISSUER=https://keycloak.lab.local/realms/lab` (HTTPS through Traefik since D-062),
`EXTENSION_OIDC_AUDIENCE=obfusk8-api`, `EXTENSION_REQUIRE_BEARER=false` (the extension in `session` mode remains usable).

### Entra ID (to configure at the establishment, not done; to validate with the IT department, D-058)

**Target: a single app registration** for oauth2-proxy and the API. In Entra ID the `sub` is specific to each application (EXT-68): with a
single registration, the cookie (oauth2-proxy's ID token) and the extension's token (access token for the API) carry the **same** `sub`
(assumed from Microsoft's documentation, to check with a test account at the establishment). Expected configuration of that registration:
- **Web platform** (oauth2-proxy, confidential client): redirect URI `https://<APP_DOMAIN>/oauth2/callback`, secret in
  `secrets/oauth2_client_secret.txt` (never in the extension).
- **"Single-page application" platform** (extension, no secret, PKCE): one redirect URI `https://<extension identifier>.chromiumapp.org/`
  per extension identifier (internal hosting, identifier set by the organization's signing key); redeeming the code through CORS from the extension's page assumes this
  platform (assumed, to validate).
- **Expose an API**: Application ID URI (e.g. `api://<client id>`) and a delegated scope `access_as_user`; version 2 access tokens
  (`requestedAccessTokenVersion: 2` in the manifest): `aud` = the registration's **client id (GUID)**.
- **Consent**: admin consent for the `access_as_user` scope (the application calls itself); assignment of the allowed users or group.
- **Optional claims**: `email` (ID token and access token); security groups (`groupMembershipClaims`), as **GUIDs**, hence `allowed_groups`
  as GUIDs.
- **Server**: `oidc_issuer_url` and `EXTENSION_OIDC_ISSUER` = `https://login.microsoftonline.com/<tenant>/v2.0`; `EXTENSION_OIDC_AUDIENCE`
  = the registration's client id (the same as oauth2-proxy's: the extension's token then goes through oauth2-proxy's main verifier, the
  case of EXT-66, accepted); `EXTENSION_REQUIRE_BEARER=true`; `EXTENSION_ALLOWED_AZP` = the registration's client id (D-077; the
  application reads `azp` in a v2.0 token, `appid` in a v1.0 token: the version is set by the API registration's
  `requestedAccessTokenVersion`, `2` recommended). With the single registration, oauth2-proxy and the extension share this id: EXT-66
  is not covered by this check there.
- **Extension** (production configuration): `oidc.clientId` = the registration's client id, `oidc.audience` = the same value,
  `oidc.scopes` = `["api://<client id>/access_as_user"]` (without this scope, Entra ID issues a token for Microsoft Graph, refused by
  the server).

**Fallback** (if the single registration is not retained): two registrations (oauth2-proxy; API and extension), hence **two pseudonyms per
agent** (cookie `sub` in `audit.log`, token `sub` in `audit-extension.log`). Re-identification must cover both (the provider's sign-in
logs per application); document quotas and rate limits are counted separately (document flow by cookie, text API by token in production).

- **Network**: oauth2-proxy must reach the provider's public keys (outbound access of D-046 / D-045 §C point 4).

## 7. Identity and audit

See [`audit-identity.md`](./audit-identity.md): the identity of every flow is the `sub` (D-057 point 9), so the audit is pseudonymised;
re-identification procedure for the DPO.
