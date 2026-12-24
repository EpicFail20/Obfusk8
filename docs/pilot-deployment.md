# Pilot deployment guide

> Version française : [`deploiement-pilote.md`](./deploiement-pilote.md). Decisions to take first (in French):
> [`preparation-pilote.md`](./preparation-pilote.md).

A **new** installation, separate from the lab ([`deployment-lab.md`](../deployment-lab.md)). **Not yet proven**: Entra ID, the outbound
network and Edge remain to be validated with the IT department.

## 1. Machine

Linux; **8 vCPUs and 16 GB of memory for 50 agents** (measured, D-097), 4 vCPUs and at least 8 GB for the default configuration
(`app` at 2 CPUs and 2 GB). Other sizes: "Sizing", section 4. Up-to-date Docker and Compose. One stack per machine. Ports 80 and 443 open to the agents'
workstations, nothing else; SSH for administration only.
Memory: provide swap or headroom; if `/tmp` is in memory (tmpfs), put no large file there, as running out of memory stops the
analyzer first (EXT-25). Clone the repository into a folder named `obfusk8` (the Compose project name, which routing expects);
working files and audit logs go to `/var/lib/anonymiseur/workdir` and `/var/log/anonymiseur-audit` (EXT-06). The `app` and analyzer
images are built on site, never pulled from a registry (EXT-01).

## 2. Images and secrets

```sh
git clone <repository> obfusk8 && cd obfusk8 && git checkout <delivered revision>
docker compose -f docker-compose.yml -f docker-compose.build.yml build   # needs the Internet: build machine
./generate-secrets.sh                                                    # NEW secrets, never the lab's
cp env.en.example .env
```

## 3. Entra ID

A single app registration (details: [`extension-oidc.en.md`](./extension-oidc.en.md) §6):

| Setting | Value |
|---|---|
| Redirect URI, Web platform | `https://<APP_DOMAIN>/oauth2/callback` |
| Redirect URI, Single-page application platform | `https://<extension id>.chromiumapp.org/`, one per browser; exact, **no wildcard** |
| Exposed API | scope `access_as_user`; `requestedAccessTokenVersion: 2` |
| Claims | `email`; security groups (GUID), **only the groups assigned to the application** (P1 licence; without it, app roles: [`pilot-preparation.md`](./pilot-preparation.md) §2) |
| Client secret | in `secrets/oauth2_client_secret.txt` only |

In `oauth2-proxy/oauth2-proxy.cfg`: `provider = "entra-id"`, `oidc_issuer_url = "https://login.microsoftonline.com/<tenant>/v2.0"`,
`allowed_groups` with the group's GUID, no `provider_ca_files`. Keep `code_challenge_method = "S256"`.

oauth2-proxy must reach `login.microsoftonline.com`, **and nothing else**: a filtered outbound network, to be designed with the IT
department. Attach neither `app` nor `app-internal` to an open network.

## 4. Configuration (`.env`)

```sh
APP_DOMAIN=<service name>
BIND_ADDRESS=<the machine's address on the agents' network>
OAUTH2_PROXY_CLIENT_ID=<client id>
ENABLE_EXTENSION_API=true
ENABLE_EXTENSION_OIDC=true
EXTENSION_OIDC_ISSUER=https://login.microsoftonline.com/<tenant>/v2.0
EXTENSION_OIDC_AUDIENCE=<client id>
EXTENSION_ALLOWED_AZP=<client id>
EXTENSION_REQUIRE_BEARER=true
EXTENSION_ALLOWED_ORIGINS=chrome-extension://<Chrome id>,chrome-extension://<Edge id>
ENABLE_DOCUMENTS_API=<true or false, as decided>
ENABLE_MANUAL_TERMS=true      # required for the pilot: without it, a value missed in a DOCX or a CSV cannot be caught (D-092)
ENABLE_SECURITY_EVENTS=true
SECURITY_EVENTS_RETENTION_DAYS=<retention set by the DPO>
AUDIT_ADMIN_GROUPS=<object id of the Entra ID group allowed to read the audit log; empty = nobody>
APP_CPUS=6.0                  # these five lines: 50 agents on 8 vCPUs and 16 GB; other sizes: "Sizing" table
APP_MEMORY=8G
MAX_CONCURRENT_ANALYSES=5
MAX_PENDING_MB=1000
MAX_PENDING_JOBS=150
```

**Long documents** (D-093). Defaults of `docker-compose.yml`, adjustable in `.env` and described in `env.en.example`: PDFs up to
120 pages and 50 MB; estimated cost `MAX_PDF_ANALYSIS_CHARS` 400,000 (about 120 pages of dense text, or 50 scanned pages); analysis
stopped at `MAX_DETECTION_SECONDS` 300 s, with no partial result; review kept `JOB_REVIEW_TTL_SECONDS` 3,600 s. Measured in the lab
through the chain: 100 dense pages in 44 s, 50 scanned pages in 134 s. Keep `OMP_THREAD_LIMIT=1` (EXT-91: without it, the OCR of a page
can go past its deadline). A raised ceiling goes with the `upload-bodylimit` label (`MAX_UPLOAD_MB` + 2 MB).

**Pending documents in memory** (D-094). `MAX_PENDING_JOBS` (20, settable) bounds their number, `MAX_PENDING_MB` the memory they
hold in the `app` service (file, detections, zones, review page; an analysis under way counts twice its file): beyond it a new
document is refused at once ("try again in a few minutes"), no review under way is ever removed. Do not raise
`MAX_PENDING_MB` or `MAX_CONCURRENT_ANALYSES` without raising the `app` service's memory (table below). The generation of the final file runs in its own process,
stopped at `MAX_DETECTION_SECONDS`; if it fails, the review is kept (EXT-93).

**Sizing** (D-096, D-097). Profile: per agent, 1 prompt a minute and one 10-page document every 10 minutes (30 % scanned pages),
10-minute review; peak: three times that rate for 15 minutes. Target: 95 % of the 10-page documents ready within 60 s at the peak, no
refusal at the average rate, prompts under 1 s.

| Agents | Machine | `APP_CPUS`, `APP_MEMORY` | `MAX_CONCURRENT_ANALYSES` | `MAX_PENDING_MB` | `MAX_PENDING_JOBS` | Status |
|---|---|---|---|---|---|---|
| 20 | 6 vCPUs, 8 GB | 4.0, 4G | 3 | 400 | 60 | **Extrapolated**: 73 pages a minute at the peak, 135 measured with this size |
| **50** | **8 vCPUs, 16 GB** | **6.0, 8G** | **5** | **1000** | **150** | **Measured**: 95th percentile 12.1 s at the average rate, 40.3 s at the peak; no refusal; prompts 0.14 s |
| 100, no peak | 8 vCPUs, 16 GB | 6.0, 8G | 5 | 1000 | 150 | **Extrapolated**: lower rate than the measured peak |
| 100, with the peak | more than one VM of this size, or a much larger one | – | – | – | – | **Not measured**: about 360 pages a minute, 175 measured ([multi-VM study](etude-multi-vm.md), in French) |

With these settings, the measured worst memory case leaves at least 25 % of `app`'s memory free (partly estimated at 4 GB). With 50 agents, the peak is close to the
machine's highest rate. The analyzer keeps 1.5 CPUs and 2 GB (0.3 CPU used). `MAX_PENDING_JOBS` above 150 also requires raising `pids`
in `docker-compose.yml` (232 reached out of 256). `MAX_CONCURRENT_PREVIEWS` (2): page previews rendered at once.
**Shared address** (NAT, Citrix): the web rate limits per address are set for the peak of 50 agents behind a single address; beyond it,
raise `upload-ratelimit` and `preview-ratelimit`, never the per-agent limits (`-user-`).

Do **not** set `COMPOSE_PROFILES`: `lab` would start Keycloak. **Certificates**: the organization's, in `traefik/certs/`, declared in
`traefik/dynamic/` in place of `lab-tls.yml`.

## 5. Extension

Build: `tools/run.sh build-prod config/<organization>.json` (extension repository; model `config/production.entra.example.json`). It
refuses the `session` mode and an issuer without HTTPS.

| Browser | Installation | Settings by policy |
|---|---|---|
| **Edge** | `ExtensionInstallForcelist`, **internal hosting**: package signed with the organization's key, internal update manifest | `ExtensionSettings`, then `3rdparty` |
| **Chrome** | Same | Same |
| **Firefox ESR** (if chosen) | `policies.json`: `ExtensionSettings`, fixed UUID, `xpinstall.signatures.required` set to `false` when the package is not signed | `3rdparty` |

**Internal distribution** (Edge, Chrome; decision D-087, extension tool D-033). Workstations **joined to an Active Directory domain**
on Windows (Chrome: also Azure AD / Entra ID or Chrome Enterprise Core; Edge: to check for a workstation joined to Entra ID only),
MDM-managed on macOS; otherwise the browser refuses an off-store forced installation.
1. The organization's key, outside any repository, kept and backed up (losing it changes the identifier):
   `openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out obfusk8-extension.pem && chmod 600 obfusk8-extension.pem`.
2. In the extension repository: `tools/run.sh build-prod config/<organization>.json`, then
   `tools/run.sh pack-crx <key> https://<internal server>/obfusk8/ <dir> --allowed-origins "<EXTENSION_ALLOWED_ORIGINS>"`
   (the first time, without `--allowed-origins`: the tool gives the identifier, to put in `EXTENSION_ALLOWED_ORIGINS` and in the
   Entra ID redirect URI, §3; afterwards, with `--expect-id <identifier>`).
3. Put `obfusk8-<version>.crx` and `update.xml` on an internal HTTPS server the workstations reach; serve the `.crx` with the
   `application/x-chrome-extension` type.
4. Policies: `ExtensionInstallForcelist` (`<identifier>;https://<internal server>/obfusk8/update.xml`) and `ExtensionSettings`
   (`force_installed`, `update_url`, `override_update_url`), templates in `policies/` (JSON for Linux, `.reg` for Windows), to carry
   into a GPO or an Intune profile.
5. Update: higher version, same key, new files put in place; the browsers follow `update.xml`.

Settings: `enforcementMode` (`guided`, `warned`, `forced`), `enforcementSites`, `idleMinutes` (shorter on a shared workstation). A policy
can only make things stricter. For Firefox, add `moz-extension://<fixed UUID>` to `EXTENSION_ALLOWED_ORIGINS` and the computed redirect URI
([`extension-oidc.en.md`](./extension-oidc.en.md) §5). **Signing key** (Edge and Chrome): it sets the extension identifier
(`EXTENSION_ALLOWED_ORIGINS`, Entra ID redirect URI); keep it off the server and back it up, losing it changes the identifier.
A manual test is mandatory before opening: Edge, and Firefox if chosen.

## 6. Checks before opening

```sh
docker compose up -d
docker compose ps --format '{{.Service}} {{.Image}}'       # neither keycloak nor an "avant-*" image
grep -c '^COMPOSE_PROFILES' .env                           # 0
grep -rn 'lab.local' .env oauth2-proxy traefik/dynamic     # no line
ss -tlnp | grep -E ':(80|443|8080) '                       # 80 and 443, on BIND_ADDRESS only
docker compose exec app grep Seccomp: /proc/1/status       # 2 (enforcing profile)
docker compose exec app printenv ENABLE_MANUAL_TERMS       # true
openssl s_client -connect <APP_DOMAIN>:443 -servername <APP_DOMAIN> </dev/null 2>/dev/null | openssl x509 -noout -issuer -enddate
```

- [ ] An agent of the group signs in; an account outside the group is refused.
- [ ] A fictitious document is analyzed, reviewed, downloaded; no word of it in `docker compose logs`.
- [ ] In a fictitious DOCX, an undetected text is selected then "Redact everywhere": the number of occurrences shows, and the text
      is absent from the downloaded file (web interface, and the extension's Documents tab if it is opened).
- [ ] The extension signs in and analyzes a prompt; a raw paste is blocked in the forced mode.
- [ ] `/metrics` and `/api/v1/version` refused without signing in, from a workstation.
- [ ] No test account in the allowed group; no lab secret.
- [ ] Backup of the audit log, `.env` and `secrets/` scheduled, and a restoration tried.

## 7. Keeping the system secure

**Watch**: monthly (first week), and immediate for a HIGH or CRITICAL advisory on an exposed component (Traefik, oauth2-proxy, `app`,
identity provider): analysis within 24 working hours, fix within 72 hours when exposed. trivy and OSV are not enough: read the projects'
own advisories too (`tools/dependencies/advisories.py`).

**Update, step by step** (commands: [`maintenance-dependances.md`](./maintenance-dependances.md), in French): check the advisory, the fixed version and
the digest at the source; tag the images in service and back up; change the versions, rebuild, scan with trivy; replay the test suites and
benchmarks **on a test machine**; put into production, check sign-in and a fictitious document; roll back at the slightest difference;
record it in `DEPENDENCIES.md`.

```sh
for s in app presidio-analyzer traefik oauth2-proxy docker-socket-proxy; do
  docker tag "$(docker inspect --format '{{.Image}}' obfusk8-$s-1)" obfusk8-local:avant-<date>-$s; done
# rollback: an override modelled on docker-compose.rollback-final6.yml
docker compose -f docker-compose.yml -f docker-compose.rollback-<date>.yml up -d
```

**Roles** (proposal): the maintainer watches, prepares and tests updates; the IT department deploys them, backs up, and maintains the host,
the certificates and the firewall; the CISO decides on any remaining vulnerability and leads incidents.

**State of the vulnerabilities on delivery day**: [`DEPENDENCIES.md`](./DEPENDENCIES.md) (in French), last check on **2026-12-22**.
