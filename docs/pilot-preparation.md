# Pilot preparation file

State as of 2026-12-22 (last update), end of the prototype's final pass. This file is **the reference for D-045**
(human decision of 2026-12-22): it takes up its items **by stakeholder**, what has to be decided or checked, and why. The number in
brackets is the D-045 item number ("D-045 item 29" remains valid); items settled or no longer applicable are in §10. Original text of
D-045, in French: [`archives/DECISIONS-detail.md`](archives/DECISIONS-detail.md#d-045--préparation-du-pilote--liste-consignée-le-2026-10-06-décisions-humaines-à-prendre-sauf-mention). Installation:
[`pilot-deployment.md`](./pilot-deployment.md). French version: [`preparation-pilote.md`](./preparation-pilote.md).

**Rule**: no real data before the pentest and before the items marked **Blocking** are cleared.

## 1. What the pilot puts into service

An obfusk8 server (documents and text API), without Internet access, behind the organization's identity provider; an extension for
Edge and Chrome, possibly Firefox ESR. Keycloak and the test accounts stay in the lab (D-046).

## 2. IT department

| To decide or check | Why | Blocking |
|---|---|---|
| Register the application in Entra ID, **a single registration** for the server and the extension (4, 24) | In Entra ID, an agent's identifier changes from one application to another: two registrations would give two pseudonyms per agent, hence two quotas and two trails | **Yes** |
| Version 2 tokens; verified e-mail; allowed group as a GUID; **only the groups assigned to the application** emitted (`groupMembershipClaims: "ApplicationGroup"`); synchronized clock (NTP) on the server (5) | The server checks which client obtained the token (`EXTENSION_ALLOWED_AZP`); an account without e-mail is refused. Beyond 200 groups, Entra ID removes the groups from the token (overage): the allowed group and the audit group (`AUDIT_ADMIN_GROUPS`) would no longer be in it. **Condition: an Entra ID P1 or P2 licence** (assigning groups to an application); without it, fallback below. This setting does not follow indirect membership: assign both groups to the application, agents as direct members. A drifting clock makes valid tokens refused (issue and expiry times) | **Yes** |
| Outbound access reserved to oauth2-proxy, to the identity provider only (4) | The rest of the stack has no Internet access; this network is not designed yet | **Yes** |
| The organization's certificate (7) | The lab's is only trusted by the test VM | **Yes** |
| Machine: **8 vCPUs and 16 GB for 50 agents** (D-097, measured); number of agents (11, 17) | Measured at the peak of 50 agents: 95 % of the 10-page documents ready within 40.3 s, no refusal, prompts under 0.2 s. For 20 agents, 6 vCPUs and 8 GB (**extrapolated**); for 100 agents with a peak, a single machine of this size is not enough (**extrapolated**). Settings: "Sizing" table of the [deployment guide](pilot-deployment.md) | **Yes** |
| **Manual test under Edge** (never done): full flow, forced mode; off-store forced installation on a workstation joined to Entra ID only (38) | Edge is the main target, with Chrome; only Chromium was tested by hand | **Yes** |
| Workstation lock (`Win + L`) reported to the extension under Windows (27) | It erases the work and the sign-in; under Linux and Firefox, only the idle timeout acts | **Yes** |
| Distribution of the extension by **internal hosting**: package signed with the organization's key, internal update manifest, forced installation (`ExtensionInstallForcelist`); identifier listed in `EXTENSION_ALLOWED_ORIGINS` | The server only accepts extensions listed exactly | **Yes** |
| **Custody and backup of the extension's signing key** | It sets the extension's identifier, listed in `EXTENSION_ALLOWED_ORIGINS` and in the Entra ID redirect URI (`<identifier>.chromiumapp.org`). Losing it changes the identifier: new installation on every workstation, server and Entra ID configuration to redo | **Yes** |
| Silent token renewal over a working day (26) | Not checked with Entra ID | No |
| Does the forced installation prevent the agent from removing access to a site? (35) | Otherwise the control stops on that site; the extension reports and logs it | No |
| Clipboard: history and sync disabled (20) | A restored text, once copied, would stay there | No |
| Shared workstations: shorter idle timeout, automatic lock (22, 32), `prompt=login` (23) | The default timeout is 60 min | Depends on the fleet |
| Firefox (33, 34): manual test under ESR, signing, Gemini and Copilot in forced mode | Secondary target, validated by automated tests only; a redacted document is blocked on Gemini and Copilot | If the pilot includes it |
| Backups: audit log, configuration, secrets (9) | No automatic backup is provided | No |

**Without a P1 licence: proposed fallback, to validate in the lab and then on the organization's tenant.** **App roles** instead of
groups: two roles in the registration (for example `Obfusk8.Utilisateur` and `Obfusk8.Audit`), assigned **user by user**; Entra ID
emits them in the `roles` claim of the ID token and of the access token. oauth2-proxy: `oidc_groups_claim = "roles"`,
`allowed_groups = ["Obfusk8.Utilisateur"]`; server: `AUDIT_ADMIN_GROUPS=Obfusk8.Audit`. Emit **no** groups claim
(`groupMembershipClaims` empty). The control is not loosened: exact match, refusal by default, an agent without the role does not get
in.
- **Checked** (Microsoft Learn and oauth2-proxy v7.15.6 code, on 2026-12-22): assigning **groups** requires P1 or P2; `roles` is emitted
  in both tokens; oauth2-proxy fills the session's groups from the claim named by `oidc_groups_claim` (default `groups`) and compares
  `allowed_groups` with them. On a groups overage, the `entra-id` provider queries Microsoft Graph: without outbound access to Graph,
  sign-in fails (refusal, never opening). Do not open that outbound access.
- **Checked in the lab with Keycloak** (2026-12-22, D-089; temporary client, roles in a `roles` claim, throwaway oauth2-proxy v7.15.6
  with `oidc_groups_claim = "roles"`): without a role, or with an unrelated role only, sign-in **refused** (callback 403,
  `/oauth2/auth` 401); with the user role, access granted and `X-Auth-Request-Groups` carries the roles
  (`obfusk8-utilisateur,obfusk8-audit`); `/api/audit` (`AUDIT_ADMIN_GROUPS=obfusk8-audit`) only recognizes the account with the audit
  role.
- **To check with the IT department** (D-045 point 37): assigning a role to a **user** without P1 on the organization's tenant; the
  extension's token flow with `roles`.
- **Cost**: each agent is assigned by hand (or by script), without groups; to plan in the arrival and departure procedure.

**Accessibility (RGAA), to discuss with the IT department.** Fixed on 2026-12-23: in the web review pages and the Documents tab, every
detected zone, every occurrence of an added text and every drawn zone can be operated with the keyboard (visible focus, Enter or
Space, state announced). **Still mouse-only**: drawing a rectangle on a PDF or an image, and unchecking on its own an occurrence that
lies inside a detected zone (with the keyboard it follows the zone). No RGAA audit was made: to decide with the IT department (audit,
or a waiver for the pilot and an adapted workstation for an agent who needs it).

## 3. Data protection officer

| To decide or check | Why | Blocking |
|---|---|---|
| Impact assessment and legal basis of the pilot | Health data; outside the project's scope | **Yes** |
| Security events log: retention (30 days by default), access, information (36) | It ties workarounds to an agent. Proposed notice: [`note-agents-evenements.en.md`](./note-agents-evenements.en.md) | **Yes** |
| Retention of the logs and of the audit (25) | oauth2-proxy's logs still hold the identity for a few refusals (below, EXT-70) | **Yes** |
| **Document under review kept 1 h instead of 10 min** (`JOB_REVIEW_TTL_SECONDS` 3,600, D-093) | Reviewing 100 pages takes more than 10 min; during that hour, the original (unredacted) document stays in the server's memory, erased at generation, deletion or expiry | **Yes** (to be reported) |
| Document audit: reading reserved to the administrators group `AUDIT_ADMIN_GROUPS` (D-086), closed when no group is set | Name this group (who reads the audit, and why) | **Yes** |
| Detection limits to tell the agents (8, section 6) | An undetected value goes out if the agent does not see it | **Yes** |
| Faces, signatures, stamps: not detected (31) | An image without text is generated only after the agent's confirmation | To discuss |

**What oauth2-proxy logs** (EXT-67 templates; lab log read again on 2026-12-22, 2,050 lines):
- **successful sign-in**: one `[AuthSuccess]` line (client address, request id, time), then one line per request (address, request id,
  time, host, method, path, status, size, duration). **No identifier of the agent**;
- **refused sign-in**: group not allowed, one `[AuthFailure]` line without identity; refusal by the identity provider, the cause in the
  standard log (`access_denied`, `sign_in_refused`), without identity. **Exception, reproduced on 2026-12-22** (temporary Keycloak
  account, fictitious unverified e-mail, deleted afterwards): sign-in refused, and the standard log writes **the e-mail in clear**, one
  line ("Error redeeming code during OAuth2 callback: email not verified: email in id_token (<e-mail>) isn't verified"); no
  `[AuthFailure]` line in this case. An account without e-mail gives the same line, with empty brackets;
- **refused token** (extension): invalid signature, expired or missing token: the cause only. Refused audience or unverified e-mail: the
  standard log's message repeats the token's claims, **e-mail, `sub` and groups** (EXT-70, accepted risk).

An identifier therefore only appears in oauth2-proxy's **standard log**, for these refusals; never in the authentication and request
lines, nor in Traefik's access log. Turning that log off would lose the startup and discovery errors. Named traceability of successful
sign-ins lies with the identity provider.

## 4. CISO

| To decide or check | Why | Blocking |
|---|---|---|
| **External pentest** (6): [`perimetre-pentest.md`](./perimetre-pentest.md) (in French) | Required before any real data | **Yes** |
| Validate the accepted risks (🟡, section 7) and those without a fix | Dated state in `DEPENDENCIES.md` (in French) | **Yes** |
| Fresh secrets (16) | The lab's were exposed in work sessions | **Yes** |
| Traceability of sign-ins at the identity provider (25) | oauth2-proxy writes no identifier for a successful sign-in; only its standard log keeps one for some refusals (§3, EXT-70) | No |
| Monitoring: alert destination, ICAP antivirus (10) | Disabled by default | No |

## 5. Legal, referents and maintainer

- **Legal**: terms of use of the allowed AI services, including the use of the data to train models and the hosting location. The
  licence is settled: AGPL-3.0 (14, EXT-05).
- **Referents**: list of allowed AI sites and chosen mode (guided, warned, forced); test of the `⟦TYPE_N⟧` markers on each (EXT-E-05,
  checked with ChatGPT only); collection of detection misses through **reconstructed cases**, never real ones (D-084).
- **Maintainer**: `ENABLE_DOCUMENTS_API` enabled or not (30); images built from a pushed branch, digests recorded (12); GitHub Actions
  still disabled (15); opening in **Word** of the DOCX files in `~/obfusk8-test-manuel/docx`.

## 6. Agent training: known limits

**Careful review is mandatory**: obfusk8 helps, it does not guarantee. **No detection figure is a guarantee**: the project's figures
(main corpus, secrets, document flow) are measured on a **synthetic corpus that was used to tune the rules**; on real documents the
rate is unknown and probably lower. Known cases where a value can slip through:
- a lone first name, without a hint ("xavier est absent");
- names in a tight list (duty roster); a name of foreign origin, a text in English;
- a long key or token on a **scanned page** or a photo (OCR misreads a random string of characters), or a long token split by a
  line break in a PDF;
- handwriting, a face, a signature.

Also tell them:
- the `⟦TYPE_N⟧` markers must be **left intact** in the AI's answer: a modified marker is not restored;
- "Nouveau prompt" (new prompt) erases the mapping but **keeps the sign-in**; "Tout effacer et se déconnecter" (clear everything and
  sign out) **ends the extension's session** ("… partout", everywhere, also closes the obfusk8 web session and the identity provider's);
- **long documents** (D-093): a PDF of at most 120 pages and 50 MB, about 120 pages of dense text or 50 scanned pages; beyond that, or
  if the analysis takes more than 5 minutes, it is **refused** with a message suggesting to **split** it (never a partial result).
  The waiting page and the Documents tab show the page under analysis ("page 34 of 80") or the wait for another document; the
  analysis can be cancelled at any time. A review not generated is lost after one hour: generate before;
- a blurry PDF page (photo or scan) is **refused**: take the photo again, sharp, flat and well lit, or use a scanner. An image (JPEG,
  PNG) without readable text, blurry included, requires the agent's **confirmation** before being generated (D-073);
- "Tout effacer et se déconnecter" at the end of a task;
- a chart or a SmartArt is removed from the document, unless the agent decides to keep it; a PDF form becomes plain text;
- a missed value: in a PDF or an image, draw a rectangle; in a DOCX or a CSV, **select** it then "Redact everywhere" (D-092): every
  occurrence is redacted, capitals and accents included, as whole words; check the count shown; the images of a DOCX are not covered
  (tick them separately). Beyond 2,000 occurrences, only the first ones are highlighted one by one, all are redacted. Possible
  refusals: a selection of fewer than two letters or digits, or of more than 200 characters (select a shorter passage, the name alone
  for instance); more than 50 texts added to the same document (cancel the useless ones); text not found (check the selection). A
  refused text is **never** redacted: do not generate while it is still visible;
- what the security events log records.

## 7. Accepted risks to review

| Finding | Risk | Justification |
|---|---|---|
| EXT-36, EXT-53 | Test passwords exposed | Lab only; fresh secrets for the pilot |
| EXT-59 | Several accounts can saturate the document queue | Per-agent quota, common ceiling |
| EXT-66 | Token meant for oauth2-proxy accepted by the API | Same user, same rights; single Entra ID registration |
| EXT-70 | Identity of a refused token in oauth2-proxy's log | Restricted access, short retention |
| EXT-85 | Hidden content not handled: transparency mask (PDF); metadata of EMF images (invisible text, TIFF and JPEG 2000 handled on 2026-12-22, D-091) | Accepted on 2026-12-22; listed in the pentest scope |
| EXT-E-01 | Restored text in the clipboard history | Deliberate copy, warning, workstation policy |
| EXT-E-19 | Lock not reported by Firefox | Idle timeout, notice shown |
| EXT-E-20 | Redacted document blocked on Gemini and Copilot under Firefox | Fails on the safe side |
| EXT-E-24 | Access to a site removed by the agent | Reported and logged |

## 8. Security maintenance

**Going live.** Before opening: fresh secrets; no test account; Entra ID instead of Keycloak; the organization's certificates; no lab
component; only ports 80 and 443 open, on `BIND_ADDRESS`. Checks, command by command: [`pilot-deployment.md`](./pilot-deployment.md) §6.

**Watch.** Monthly, first week of the month. **Immediate** for a HIGH or CRITICAL advisory on an exposed component (Traefik,
oauth2-proxy, `app`, identity provider): analysis within 24 working hours, fix within 72 h if the organization is exposed. trivy and OSV
are not enough: also read the projects' advisories (EXT-86).

**Update procedure** (details, in French: [`maintenance-dependances.md`](./maintenance-dependances.md)):
1. check the advisory, the fixed version and the digest **at the source**;
2. tag the images in service and back up (audit log, `.env`, secrets);
3. change the versions, rebuild, scan with trivy;
4. **on a test machine**, replay the suites and benchmarks: corpus ≥ 0.953, secrets 21/21, document zones, tokens (regression
   thresholds on the synthetic corpus, not a detection guarantee);
5. go live, check the sign-in and a fictitious document;
6. at the slightest deviation, go back to the tagged images (`docker-compose.rollback-*.yml` override);
7. record it in `DEPENDENCIES.md`.

**Who does what** (proposal, to validate):

| Task | IT department | CISO | Maintainer |
|---|---|---|---|
| Monthly watch and urgent advisories | Informed | Receives the list, arbitrates the risks | **Does** |
| Preparing and testing an update | Provides the test machine | — | **Does** |
| Going live, backup, rollback | **Does** | Informed | Assists |
| Host system, Docker, certificates, firewall | **Does** | Checks | — |
| Accepting a remaining vulnerability | Consulted | **Decides** | Proposes, justifies |
| Security incident | Isolates | **Leads** | Analyses, fixes |

**To settle**: the IT department needs a separate test machine, and a backup for the maintainer (a single person today).

**State of the vulnerabilities on delivery.** Last check: **2026-12-22** (trivy 0.77.0, database of 2026-12-21, all images in service).
Table and justifications: [`DEPENDENCIES.md`](./DEPENDENCIES.md), "État des vulnérabilités au 2026-12-22". **To redo on delivery
day.** No fixable HIGH or CRITICAL vulnerability according to trivy in the delivered images; Traefik and oauth2-proxy: no published
version fixes them (EXT-72, EXT-73).

## 9. Findings still open (⏳), classified

Review on 2026-12-21 of all the open findings of both repositories. The others are cited above (EXT-72, EXT-73, EXT-E-02, EXT-E-05,
EXT-E-17, EXT-E-27; EXT-85 accepted, §7; EXT-05 settled, §5). **Classification validated on 2026-12-22.**

| Class | Findings | What to do |
|---|---|---|
| Detection limits: human review, training (§6) | EXT-18 (proper-noun filter), EXT-19 (analysis in French only), EXT-32 (names in a dense list). EXT-40, EXT-41 and EXT-42 lifted on 2026-12-22 (D-091) | Listed in the training; handled with detection, after the pilot (D-083) |
| To decide before the pilot | EXT-68 (identity under Entra ID) | Choose the application registration if the organization uses Entra ID |
| To check in the manual test | EXT-E-14 (session lock under Windows and Edge) | On a pilot workstation |
| Operations | EXT-01 (images built locally, not published), EXT-06 (Compose project name and fixed paths), EXT-25 (host without swap) | Covered in the deployment guide: name `obfusk8`, paths, host sizing |
| Lab or tests only | EXT-63, EXT-65, EXT-69, EXT-E-03, EXT-E-13, EXT-E-25, EXT-E-26 | No action for the pilot |

## 10. D-045 items settled or covered elsewhere

So that every D-045 number has its place here. State as of 2026-12-22.

| Item | Subject | State |
|---|---|---|
| 1 | Phase 2 ter validated and merged | Done on 2026-10-07 (`5873e0e`) |
| 2 | EXT-51 and EXT-47 (quota, mandatory identity for documents) | Handled by the "availability" phase (D-048, D-050); residual risk EXT-59, §7 |
| 3 | Keycloak exposure (EXT-54, EXT-55) | Not applicable to the pilot: Keycloak is lab-only (D-046) |
| 8 | Warning to pilot users: mandatory review, known false negatives | Covered in §6 (agent training) |
| 13 | Text API disabled unless the pilot includes the extension | The pilot includes the extension (§1): text API enabled |
| 18 | Option 2 of D-010: the extension's own OIDC token | Done and proven in the lab (D-057); the configuration at the organisation's provider remains (§2, items 4 and 24) |
| 19 | Automatic erasure on lock and after inactivity | Done (extension D-014, D-058); check under Windows and Edge: item 27, §2 |
| 21 | OIDC issuer over HTTPS mandatory | Done: every build of the extension requires an `https:` issuer (extension D-019) |
| 28 | Embedded images of PDF text pages read | Done in lot 3 of the final pass (D-080, validated on 2026-12-21) |
| 29 | Time limit actually enforced on document processing | Done in lot 2 of the final pass (D-079, validated on 2026-12-21) |
