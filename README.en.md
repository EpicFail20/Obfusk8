<p align="center"><img src="docs/logo-badge.svg" width="120" alt="Obfusk8"></p>

# Obfusk8 — self-hosted anonymization of documents and prompts

🇬🇧 English | 🇫🇷 [Français](./README.md)

Obfusk8 detects and redacts personal information (names, dates, identifiers, addresses…) in **documents** (PDF, DOCX, CSV, PNG and JPEG
images, with OCR) and in **prompts** meant for an AI service, through a browser extension. Everything runs on your own server, **with no
Internet access**: no data is sent to a third party. Detection relies on [Presidio](https://github.com/microsoft/presidio) and the
project's own recognizers; a **human review** is mandatory before every result.

> ⚠️ **Before any use on real data**, read [`SECURITY.md`](./SECURITY.md): protections in place, known limitations and the points that
> remain your responsibility (TLS certificate, pentest, monitoring). Project status: **prototype**, before pilot and pentest.

## Who it is for

An organisation (hospital, public body, company) whose staff handle sensitive data, medical data in particular, and want to share it or
submit it to an AI without exposing it. Each audience finds its entry point in the [Documentation](#documentation) table.

## Features

- **Documents** in the web interface or the extension's Documents tab: detection, **review screen** (accept, ignore, add), real redaction
  (text removed, pixels blacked out), metadata and hidden content purged; scanned pages and photos read by OCR.
- **Prompts** in the extension (Chrome, Edge, Firefox): pseudonymization with `⟦TYPE_N⟧` markers, then local restoration of the AI's
  answer; guided, warned or forced mode, chosen by the organisation.
- **Detection themes** (medical, IT, accounting); no client-side setting can weaken detection.
- **Delegated authentication** to an OIDC provider (Entra ID, Okta, Keycloak…) through oauth2-proxy; audit log without content.
- **Hardening**: read-only containers, enforcing seccomp profile, images pinned by digest, rate and size limits.

## Architecture in one figure

```
 Browser ────┐                                   ┌─ Identity provider (OIDC)
 Extension ──┴─► Traefik (TLS, limits) ─► oauth2-proxy ─┘
                        │
                        ▼
                 app (FastAPI, seccomp) ─► presidio-analyzer        (no Internet access)
```

Components, flows, threat model and security measures in detail: [`docs/architecture.md`](./docs/architecture.md) (in French).

## Starting the lab

Requirements: Docker ≥ 24.0 and Compose ≥ v2.20; a VM with at least **4 vCPU and 8 GB**; an internal domain name. The complete
step-by-step guide (lab Keycloak, certificate, extension): [`deployment-lab.md`](./deployment-lab.md).

```bash
git clone https://github.com/EpicFail20/obfusk8.git && cd obfusk8
cp env.en.example .env           # then fill in .env (every variable is documented there)
./generate-secrets.sh
docker compose -f docker-compose.yml -f docker-compose.build.yml build   # app and analyzer images, built locally
docker compose --profile lab up -d                                       # lab profile: lab Keycloak, never in production
docker compose ps
```

Then open `https://<your-domain>`: you are redirected to the identity provider. The OIDC client secret goes in
`secrets/oauth2_client_secret.txt`, **never** in `.env`. A pilot is a fresh installation, without Keycloak or any lab secret:
[`docs/pilot-deployment.md`](./docs/pilot-deployment.md).

**Configuration**: everything goes through `.env` ([`env.en.example`](./env.en.example), [`env.fr.example`](./env.fr.example)). The
`MAX_*` limits have safe defaults; the extension's features (`ENABLE_EXTENSION_API`, `ENABLE_EXTENSION_OIDC`, `ENABLE_DOCUMENTS_API`) are
disabled by default; ICAP antivirus (`AV_*`, `ICAP_*`) and syslog alerts (`ALERT_SINK`, `SYSLOG_HOST`) are optional. The organisation's
identity provider (Entra ID, Okta…): no code change, see
[`deployment-lab.md`](./deployment-lab.md#real-deployment-the-establishments-identity-provider). **Themes**: JSON files in `app/themes/`.

## Documentation

| You are | Read |
|---|---|
| User | [`user-guide-en.md`](./user-guide-en.md) |
| IT department, administrator | [`deployment-lab.md`](./deployment-lab.md), [`docs/pilot-deployment.md`](./docs/pilot-deployment.md), [`docs/pilot-preparation.md`](./docs/pilot-preparation.md), [`docs/extension-oidc.en.md`](./docs/extension-oidc.en.md) |
| CISO, pentester | [`SECURITY.md`](./SECURITY.md), [`docs/perimeter-pentest.en.md`](./docs/perimeter-pentest.en.md), [`docs/architecture.md`](./docs/architecture.md) and [`docs/FINDINGS.md`](./docs/FINDINGS.md) (in French) |
| Data protection officer | [`docs/audit-identity.md`](./docs/audit-identity.md), [`docs/note-agents-evenements.en.md`](./docs/note-agents-evenements.en.md), [`docs/pilot-preparation.md`](./docs/pilot-preparation.md) §3 |
| Extension developer | [`docs/api-extension.en.md`](./docs/api-extension.en.md) (API contract) |
| Maintainer (documents in French) | [`docs/architecture.md`](./docs/architecture.md), [`docs/DECISIONS.md`](./docs/DECISIONS.md), [`docs/historique.md`](./docs/historique.md), [`docs/maintenance-dependances.md`](./docs/maintenance-dependances.md), [`docs/DEPENDENCIES.md`](./docs/DEPENDENCIES.md), [`CLAUDE.md`](./CLAUDE.md) |

**Reporting a vulnerability**: responsibly, without public disclosure — see
[`SECURITY.md`](./SECURITY.md#reporting-a-vulnerability).

## Versions

Semantic versioning; version history in the [GitHub Releases](../../releases). On every `vX.Y.Z` tag, the workflow publishes
`ghcr.io/epicfail20/obfusk8-app` and `ghcr.io/epicfail20/obfusk8-presidio-analyzer` (tags `X.Y.Z` and `sha-<commit>`, never `latest`),
referenced by digest. The development version (`0.2.0-dev`) is only built locally and is not published.

## Licence

GNU Affero General Public License, version 3.0 (AGPL-3.0): see [LICENSE](./LICENSE).

The list of given names `app/name_hints_firstnames.txt` (name hints of the text API) is **not** under the AGPL-3.0: it stays under the
[Licence Ouverte / Open Licence version 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence) (Etalab). Source: INSEE,
"[Fichier des prénoms](https://www.insee.fr/fr/statistiques/8595130)" (État civil), national file, births 1900-2025, published and last
updated on 2026-07-16. Transformations: INSEE rare-name group removed, lower case, births summed (duplicates merged), given names with at
least 500 births. Full notice: [NOTICE](./NOTICE).
