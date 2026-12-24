# Text API for the browser extension — contract v1

> Version française : [`api-extension.md`](./api-extension.md).
> Status: **implemented** (phase 1), extended in phase 2 (D-014 normalization, D-020 401 without redirect) and in phase 2 bis
> (D-035 403 on missing identity, D-030 fingerprint). Reviewed end to end from a client's point of view on 2026-10-05 (§3.1).
> Phase 3 (D-054): extension origin required (§8.1), prototype authenticated by the session cookie (§8).
> "Option 2" phase (D-057): the extension's own OIDC token (§8), identity = `sub` (`X-Auth-Request-User` alone), 401 `bearer_required`.
> The reasoning behind each choice is in [`DECISIONS.md`](./DECISIONS.md).

## 1. Purpose

Let a future browser extension send a **prompt** (free text) to the Obfusk8 server before it goes to an AI service, in order to **detect**
sensitive data in it, or to **pseudonymize** it (replacement with placeholders that the client can reverse).

Principles, inherited from the project doctrine:

- **Same engine as the document flow**: same themes, same thresholds, same normalization, same value propagation. One more step, for the
  text API only (EXT-46, D-064): the **name hints** (`app/name_hints.py`) for names typed in lower case (given names of the INSEE list
  and context cues, on the analysis copy, length kept); the document flow does not have it.
- **No client parameter can weaken detection**: no threshold, no list of entity types to disable, no client-supplied recognizer.
  Any unknown field is rejected (422).
- **Stateless**: nothing on disk, nothing kept beyond the request, no restore endpoint.
- **Human review remains mandatory**: the API cannot enforce it by itself. It is the extension's job to show the user what was detected
  and let them correct it before sending (later phase, decision D-011).
- **Disabled by default**: `ENABLE_EXTENSION_API=false`. The routes then do not exist (404, the same response as today).

## 2. Endpoints

Versioned prefix **`/api/v1/`** (D-001). A future incompatible change will take the form of a new `/api/v2/` prefix; the extension also checks
`api_version` (major.minor) returned by `GET /api/v1/version`. **Version rule** (D-041): until the first publication, the contract evolves freely
and `api_version` stays `1.0`; afterwards, any change visible to a client bumps `api_version` (minor if compatible, major and a new prefix
otherwise).

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/version` | API and detection configuration version, available themes, size limit |
| `POST` | `/api/v1/text/analyze` | Detection: list of entities with their offsets |
| `POST` | `/api/v1/text/pseudonymize` | Pseudonymized text and mapping table |
| `POST` | `/api/v1/documents` | Documents (D-068, §2.4): file upload, detection, review data |
| `GET`, `DELETE` | `/api/v1/documents/{job_id}` | Review (reloaded tab); cancels a review or deletes a result |
| `GET` | `/api/v1/documents/{job_id}/pages/{n}`, `…/images/{i}` | Page preview (PDF, image); image of a DOCX |
| `POST` | `/api/v1/documents/{job_id}/finalize` | Builds the final file from the review |
| `GET` | `/api/v1/documents/{job_id}/result`, `…/result/pages/{n}` | Final file (deleted at the first complete download); preview of its pages |

All routes go through the existing chain: Traefik → `oidc-auth` (oauth2-proxy) → rate limiting → body cap →
`gateway-secret@file` → application. They have their **own Traefik router** (§7), without `oauth2-errors` since phase 2 (§8).

### 2.1 `GET /api/v1/version`

200 response:

```json
{
  "api_version": "1.0",
  "detection_config": "3f1c9a0b7e2d4c55",
  "analyzer_language": "fr",
  "analyzer_recognizers": "a41c07d29e5b3f18",
  "presidio_version": null,
  "themes": [
    {"key": "compta", "label": "Accounting"},
    {"key": "it", "label": "IT / Infrastructure"},
    {"key": "medical", "label": "Medical"}
  ],
  "max_text_chars": 20000
}
```

- `detection_config`: fingerprint (SHA-256 truncated to 16 hex characters) computed at startup over the canonical content of the themes,
  the common recognizers, the text-API-specific recognizers, `DEFAULT_SCORE_THRESHOLD`, the analysis language and, since phase 2 bis
  (D-030), the **versions** of what shapes the result outside the configuration: version of the Unicode normalization
  (`NORMALIZATION_VERSION`), version of the other detection steps of the code (`DETECTION_PIPELINE_VERSION`: upper case, dashes, block
  chunking, D-012 propagation, D-004 overlap merge; 2 since EXT-46), version of the name hints (`name_hints.VERSION`: rules and
  fingerprint of the given-name list, D-064), **declared** versions of presidio-analyzer, spaCy and the French model
  (`app/analyzer_versions.json`, which the analyzer build checks against what is installed). It changes as soon as any
  of these changes. Compatible change: same field, same format, more sensitive. The extension can display or log it to know which configuration a text was checked with.
- `analyzer_recognizers`: fingerprint (16 hex characters) of the list of recognizers actually loaded by `presidio-analyzer` for the analysis
  language, queried on the first call then cached; `null` if the analyzer does not answer (D-013).
- `presidio_version`: always `null` for now, since Presidio's REST API does not expose its version (D-013).
- `label`: label in the server's `UI_LANG` language (`app/i18n/themes.json`).

### 2.2 `POST /api/v1/text/analyze`

Request (`Content-Type: application/json`, UTF-8 encoding):

```json
{"text": "Bonjour, je suis Camille Martin, joignable au 06 12 34 56 78.", "theme": "medical"}
```

| Field | Type | Rule |
|---|---|---|
| `text` | string | Required, at least 1 character, at most `MAX_TEXT_CHARS` code points (beyond: 413). Lone UTF-16 surrogate: rejected. |
| `theme` | string or `null` | Optional. Key of an existing theme (`GET /api/v1/version`). Unknown theme: **422**, never a silent fallback to "no theme". Absent or `null`: `DEFAULT_SCORE_THRESHOLD`, like the document flow without a theme. |

Any other field (for instance `score_threshold`, `entities`, `ad_hoc_recognizers`) is rejected with 422.

200 response:

```json
{
  "request_id": "8f0d6c3e1b2a4f5e9d7c6b5a4f3e2d1c",
  "theme": "medical",
  "text_length": 61,
  "text_length_utf16": 61,
  "entities": [
    {"entity_type": "PERSON", "start": 17, "end": 31, "start_utf16": 17, "end_utf16": 31},
    {"entity_type": "PHONE_NUMBER", "start": 46, "end": 60, "start_utf16": 46, "end_utf16": 60}
  ]
}
```

- **Offsets on the string exactly as received**, given twice (D-002): in Unicode code points (`start`/`end`, Python indexing) and in UTF-16
  code units (`start_utf16`/`end_utf16`, JavaScript indexing: `text.slice(start_utf16, end_utf16)`). The two differ as soon as a character outside
  the Basic Multilingual Plane (emoji, some ideographs) precedes the entity. `end` is exclusive.
- Before detection, the server normalizes the text (D-014): format characters removed (zero-width, bidirectional controls, soft hyphen),
  special spaces and control characters replaced by a space, ligatures expanded, typographic apostrophes, NFC recomposition, then capitals
  and typographic dashes as before. **Returned offsets always refer to the text received**: a value containing an invisible character is
  returned with it ("Camille\u200bMartin" also covers the zero-width character), it is never cut in two. An invisible character right
  before or right after a value is not part of it.
- Entities are sorted by `start`, then `end`. **They may overlap** (two recognizers on the same passage): the client must not assume disjoint intervals.
- Entities include those found by **propagation**: every other exact occurrence of an already detected value is reported too (D-012).
- **No score** (D-003): Presidio scores are not calibrated; a client filtering on them would create false negatives.
- Entity types: those of Presidio and of the themes (`PERSON`, `LOCATION`, `EMAIL_ADDRESS`, `PHONE_NUMBER`, `DATE_TIME`, `PATIENT_ID`, `FR_NIR`…),
  plus the text-API-specific ones, active whatever the theme (`app/themes/extension/`): `SECRET` (PEM private keys, JWT, URIs with credentials,
  `password`/`token`/`secret`/`api_key` assignments, `Authorization` headers, AWS, Google Cloud, Azure, GitHub, GitLab, Slack, Telegram and Stripe
  keys). Since phase 2, `CREDIT_CARD`, `FR_NIR` (EXT-08) and `EMAIL_ADDRESS` whatever the domain, internal ones included (EXT-23), are
  detected by the recognizers common to every flow (`app/themes/common.json`), documents included. The client must treat any
  unknown type as sensitive.

### 2.3 `POST /api/v1/text/pseudonymize`

Request: same as `analyze`.

200 response:

```json
{
  "request_id": "0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f",
  "theme": null,
  "text": "Bonjour, je suis ⟦PERSON_1⟧. ⟦PERSON_1⟧ est joignable au ⟦PHONE_NUMBER_1⟧.",
  "mapping": [
    {"placeholder": "⟦PERSON_1⟧", "entity_type": "PERSON", "original": "Camille Martin"},
    {"placeholder": "⟦PHONE_NUMBER_1⟧", "entity_type": "PHONE_NUMBER", "original": "06 12 34 56 78"}
  ]
}
```

Rules:

1. **Detection identical to `analyze`** (same text, same theme: same entities).
2. **Overlaps**: overlapping entities are merged into a single replaced passage (the union of the intervals). The type kept is that of the longest
   entity; on a tie, `SECRET` wins, then alphabetical order (deterministic rule, D-004).
3. **The same value gets the same placeholder throughout the text.** The key is the exact original value (case-sensitive): "Camille Martin"
   and "CAMILLE MARTIN" get two distinct placeholders, which guarantees exact restoration.
4. **Placeholder format**: `⟦TYPE_N⟧`, with `⟦` (U+27E6) and `⟧` (U+27E7), `TYPE` the entity type, `N` an integer starting at 1 per type (D-004).
   These brackets practically never appear in ordinary text or in code.
5. **No collision**: if a candidate placeholder already appears in the received text, the next number is used. A `mapping` placeholder therefore
   appears in the returned text **only** where the server put it.
6. **Client-side restoration**: replace each `placeholder` with its `original` in the AI service's response. The server keeps nothing; there is
   no restore endpoint.
7. `mapping` is sorted by first appearance in the text. **It contains the sensitive data in clear**: the extension must keep it in memory only
   for the duration of the conversation, never in persistent storage or in logs.

### 2.4 Documents: `/api/v1/documents` (D-068)

The extension's "Documents" tab: the **existing document flow** (same detection, same rules, same processing thread, same quotas,
same audit log as the web interface), exposed as JSON. Flag `ENABLE_DOCUMENTS_API` (off by default; requires `ENABLE_EXTENSION_API`
and `ENABLE_EXTENSION_OIDC`). Code: `app/documents_api.py`.

**Checks, in this order, on every route**: identity (403 `forbidden`), **access token always required** (401 `bearer_required`, lab
included, whatever `EXTENSION_REQUIRE_BEARER` says: a request authenticated by the cookie is refused), token client (403 `client_refused`, `EXTENSION_ALLOWED_AZP`, D-077), `Origin` (§8.1: required and
allowed on `POST` and `DELETE`; checked when present on `GET`, 403 `origin_refused`), then the body is read. A malformed, unknown,
expired `job_id` **or one belonging to another user** gets the same 404 (`Job not found or expired`), and nothing changes. Every
response: `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'`, an
`X-Request-ID` header. Errors: JSON `{"detail": …, "request_id": …}`, translated message (`UI_LANG`); errors of the document flow keep
their status and message (413 size, 400 type or unreadable file, 429 per-user quota with `Retry-After`, 503 global cap; 400 for a
PDF whose estimated cost exceeds `MAX_PDF_ANALYSIS_CHARS` (400,000 by default, about 120 dense pages or 50 scanned pages, with the
proposal to split it), EXT-75, D-069, D-093, or one of whose scanned pages could not be read by the OCR
or was read too poorly, D-071, the message naming the page; 400 for an image read too poorly and for a PDF over the time limit, with the proposal to split it, D-072).

**`POST /api/v1/documents`** — `multipart/form-data`: `file` (required) and `theme` (optional; a theme key from
`GET /api/v1/version`, else 422). Any other field: 400. Size `MAX_UPLOAD_MB`, antivirus, type from the content, quota **shared with the
web interface** (`MAX_PENDING_JOBS_PER_USER`, `MAX_PENDING_JOBS`). **Background analysis** (passe finale, lot 2): size, identity and quota
are checked at once (refusal in the upload's answer); otherwise **202** `{"job_id": "<32 hex>", "state": "analysing"}`, and the analysis
(antivirus, type, detection) runs in a child process stopped at the deadline (`MAX_DETECTION_SECONDS`, 300 s, plus
`DETECTION_KILL_MARGIN_SECONDS`, 10 s; D-093). Analyses take their turn (`MAX_CONCURRENT_ANALYSES` at once, one per user at most). The
client asks `GET /api/v1/documents/{job_id}` (the extension: every second): `{"job_id", "state": "analysing"}` while it runs (with
`?progress=1`, D-093: `{"job_id", "state": "analysing", "progress": {"queued": <boolean>, "page": <integer>, "pages": <integer>}}`,
`queued` true while the analysis waits for its turn, `page` of `pages` the page of a PDF under analysis, 0 and 0 while unknown; without
the parameter, exactly the two fields), then the review below (200), or the analysis's refusal, **once**, with its status
and message (400 unreadable or too long document, 503 antivirus…), after which the job is unknown (404). `DELETE` during the analysis
cancels it (process stopped, place freed, audit `cancellation`). Review:

```json
{"job_id": "<32 hex>", "kind": "pdf", "theme": null, "expires_in_seconds": 900, "unlocated": {},
 "zoom": 2.0, "pages": [[595.0, 842.0]],
 "zones": [{"id": "<12 hex>", "page": 0, "rect": [72.0, 70.1, 160.4, 83.6], "entity_types": ["PERSON"], "group": "<12 hex or empty>"}]}
```

- **PDF, image**: `pages` = size of each page **in page units** (PDF points; pixels of an image), `rect` in page units, origin top-left;
  `zoom` = factor of the previews (`pages/{n}` is rendered at `zoom` × the page size). `unlocated`: types and counts of values detected
  but not located on the page (the web interface's warning, EXT-35).
- **PDF** (D-069, EXT-74): `scanned_pages`, indexes of the pages read by the OCR (pages without exploitable text or covered by images;
  rebuilt as an image at finalization); `unanalyzed_image_pages`, indexes of the text pages carrying inserted images that are not read.
  Increasing lists, empty otherwise; absent for an image and from an earlier server. The client shows a warning for each (same texts as
  the web interface).
- **Image** (D-073): `unreadable_image: true` when the image has no readable text; absent otherwise (and from an earlier server). The
  client shows the confirmation box (same text as the web interface) and sends the finalization only once it is ticked.
- **DOCX**: `blocks` (`id`, `label`, `text`), non-empty blocks in order, cut at `MAX_REVIEW_ROWS` (`truncated`); `zones` with `block`,
  `start`, `end` (code points) and `start_utf16`, `end_utf16` (UTF-16 units); `images` (`index`, `content_type`, `bytes`,
  `previewable`), not masked by default: the pictures the document displays (inline, anchored, tables, headers and footers, notes, VML
  pictures); `hidden_images` (EXT-94): number of pictures attached to the document but displayed nowhere, neither offered nor kept in
  the final file (D-082); the client tells the agent when it is not zero; absent from an earlier server.
- **CSV**: `rows` (cells), cut at `MAX_REVIEW_ROWS` (`truncated`, `total_rows`); `zones` with `block` = `"row:column"`.
- `group`: zones of the same repeated value; the web interface unchecks every zone of a group in one click.
- This data contains the document's text: keep it in the page's memory only, never in any storage.

**`GET /api/v1/documents/{job_id}`** — the analysis's state (`{"job_id", "state": "analysing"}`), then the same review while the job
is pending (`JOB_REVIEW_TTL_SECONDS`, 60 min, D-093). `?progress=1`: see `POST` above.
- **DOCX, objects** (D-084): `objects`, charts, SmartArt and other graphic objects: `index`, `kind` (`chart`, `smartart`, `other`),
  `location` (block label), `page` (**estimated**, `null` outside the body), `text`, `zones` (detections in that text: `start`, `end`,
  `start_utf16`, `end_utf16`, `entity_types`). Absent from an earlier server. **An object is removed unless the client keeps it.**
- **DOCX, CSV, terms** (D-092): `term_search`, `true` when the `…/terms` route below answers (`ENABLE_MANUAL_TERMS=true`), `false`
  otherwise; absent from an earlier server. The client offers the "Redact everywhere" tool only when it is `true`.

**`POST …/terms`** (D-092, DOCX and CSV) — strict `application/json`, `{"term": "<text selected by the agent>"}`: the text travels
**in the body, never in the URL**. The server searches every occurrence in the whole document (body, tables, headers, footers, notes;
charts and SmartArt apart), on the text normalized as for detection (invisible characters, special spaces, decomposed forms), ignoring
case, accents and the kind of dash, **as whole words** (`_`, `-`, the apostrophe and punctuation are word limits). Answer:

```json
{"term_id": "<12 hex>", "count": 3, "hidden": 1, "objects": [0],
 "occurrences": [{"id": "<12 hex>", "block": 0, "start": 11, "end": 23, "start_utf16": 11, "end_utf16": 23}]}
```

`occurrences`: those of the blocks the review shows, `MAX_TERM_OCCURRENCES_SHOWN` (2,000) at most; `hidden`: the others (beyond the
`MAX_REVIEW_ROWS` cut or that number), masked too: **no number of occurrences is refused**; `count` = both;
`objects`: indexes of the charts and SmartArt where the text appears (not masked in them: keeping one takes the confirmation of
D-084). **These occurrences are exactly those the finalization masks**: the server keeps them with the job, the client sends ids
back only. The same text again gives the same `term_id`. Refusals (400, translated message, without the text): fewer than two letters
or digits, more than `MAX_TERM_CHARS` characters, not found, more than
`MAX_MANUAL_TERMS` texts per document, PDF or image. Flag off: 404 like an unknown job. The text is neither kept (only its positions)
nor logged.

**`GET …/pages/{n}`** — PNG preview (PDF) or original image (image) of page `n`. **`GET …/images/{i}`** — image `i` of a DOCX (PNG,
JPEG, GIF, BMP up to `MAX_DOCX_IMAGE_PREVIEW_BYTES`; otherwise 404 "no preview").

**`POST …/finalize`** — `application/json`, strict (unknown field, invalid type or value: 400; body over 128 KiB: 413):

```json
{"excluded": ["<zone id>"], "manual_zones": [{"page": 0, "rect": [x0, y0, x1, y1]}], "redacted_images": [0]}
```

Detected zones are **masked by default**; `excluded` lists those the agent unchecked. `manual_zones` (PDF and image only, else 400):
rectangles in page units, `x0 < x1`, `y0 < y1`, finite, existing page. `redacted_images` (DOCX only): indexes of the images to replace by
a black square. `kept_objects` and `confirmed_objects` (DOCX, optional, D-084): indexes of the objects to keep, and
of those whose keeping the agent confirmed; 400 when a kept object holds a detection, or a text the agent added (D-092), without being
confirmed, or for an unknown index (the job is kept). `manual_terms` and `excluded_term_occurrences` (DOCX, CSV, optional, D-092): the
`term_id`s the agent kept and the occurrence `id`s they unchecked; an unknown `term_id` is refused (400, the job is kept), an unknown
occurrence unchecks nothing. An accepted redaction that could not be applied gives 500 `redaction_incomplete`: nothing is generated
and **the job goes back to the queue** (the agent keeps the review, retries or cancels). The answer carries `removed_objects` (`kind`, `location`, `page`). `image_checked` (strict boolean, optional, D-073): the agent's confirmation, required when the review carries
`unreadable_image` (400 otherwise, the job is kept), ignored otherwise; a client sends it only when asked. Caps: `MAX_EXCLUDED_IDS`, `MAX_MANUAL_ZONES`, `MAX_DOCX_IMAGES` (400, same messages as the web interface). Response:
`job_id`, `kind`, `filename` (`caviarde_<theme>_<8 chars>.<ext>`, the web interface's convention), `entities_found`,
`total_redactions` (counted **per zone**, D-073), `manually_excluded`, `manually_added`, `expires_in_seconds` (`FILE_TTL_SECONDS`).

**`GET …/result`** — the final file, **to its owner only**, `Content-Disposition: attachment`. It is **deleted at the first complete
download**; otherwise on `DELETE` or after `FILE_TTL_SECONDS` (10 min). It is stored out of reach of the web interface's
`/api/download/{job_id}`, which has no owner check (audit 1.18). **`GET …/result/pages/{n}`** — preview of the final file (PDF, image)
before downloading.

**`DELETE …/{job_id}`** — cancels a review (`{"status": "cancelled"}`, quota place given back) or deletes a result
(`{"status": "deleted"}`). Available even with `ENABLE_JOB_CANCEL=false`: the extension uses it at every erasure.

**Audit**: `audit.log`, the same events as the web interface (finalization, `cancellation`), with `"channel": "extension"`, plus
`deletion` (result deleted before download). No file name, no content; application log: identifiers, sizes, counts.

**Timeouts**: Traefik 3.7 sets none on waiting for the response (`writeTimeout` 0, `responseHeaderTimeout` 0, defaults);
`readTimeout` (60 s by default) bounds **reading the request**, body included. Measurements and the client's timeout: the phase report
(`docs/archives/comptes-rendus/phase-documents-report.md`).

### 2.5 Security events: `POST /api/v1/events` (final pass, lot 4; D-045 point 36, D-081)

Disabled by default (`ENABLE_SECURITY_EVENTS`, requires `ENABLE_EXTENSION_OIDC`): the route does not exist. Sent by the extension's
service worker only: the extension's token **always required** (whatever `EXTENSION_REQUIRE_BEARER` says), its client checked
(`EXTENSION_ALLOWED_AZP`, D-077), the extension's `Origin` **required**.

Body (JSON, 512 bytes at most, exactly these three fields):

| Field | Values |
|---|---|
| `type` | `warned_bypass` ("Continue anyway" in the warned mode), `host_access_removed`, `host_access_restored` (a site's, or the server's, permission withdrawn or given back), `policy_invalid` (the extension's policy is invalid) |
| `site` | a host name only (`chatgpt.com`), or `null`; never a URL, a path or a query |
| `mode` | `guided`, `warned`, `forced` |

Answers: 201 `{"status":"recorded"}`; 401 `bearer_required`; 403 (identity, client, origin); 413 (body too large); 422
`security_event_invalid` (unknown type, extra or missing field, a site that is not a host name). A refusal writes nothing.
Client behaviour: 2xx sent; 401, 429, 5xx or server out of reach: keep it and retry later (bounded queue in `storage.session`, 50
events, the oldest leaving first, erased with everything else); any other refusal: drop the event.

**Dedicated journal** `AUDIT_DIR/security-events.log`, separate from the document audit, one JSON line per event: `timestamp` (server),
`event`, `user` (`sub`), `site`, `mode`, `client`, `request_id`. Never a text, a length, a file name or a path. The server also writes
`object_kept` (an object of a DOCX kept, D-084: `object`, its type, and `detections`, boolean) and `image_confirmation` there when an image confirmed without readable text (D-073) is finalized, with the job's id as `request_id` (the
link with `audit.log`) and the channel; this type is never accepted from a client. Rotated every night; files older than
`SECURITY_EVENTS_RETENTION_DAYS` deleted (**30 by default, to be set by the DPO**, with the access to the journal and the agents'
information: `docs/note-agents-evenements.en.md`). Traefik router `app-events`: 30 requests a minute per user (burst 20), 1 KiB body.

## 3. Errors

Same format as the application's existing errors (`detail` field), plus the correlation identifier:

```json
{"detail": "The text exceeds the maximum allowed size (20000 characters).", "request_id": "8f0d6c3e1b2a4f5e9d7c6b5a4f3e2d1c"}
```

- `detail` is translated (`app/i18n/`, `UI_LANG` language) and **generic**: never an echo of the submitted text, a trace, a path or a field value.
  FastAPI's default validation message, which copies the offending value, is not used (D-009).
- `request_id` (32 hex characters) is also sent in the `X-Request-ID` header of **every** v1 response, successes included. It is repeated in the
  application logs and in the audit log so a request can be traced.

| Code | Case |
|---|---|
| 400 | Body not UTF-8, invalid JSON (including a lone surrogate in a `\u` escape) |
| 401 | Missing or wrong gateway secret (request bypassing Traefik) — existing application response, without `request_id` |
| 401 | **Unauthenticated** (no session, expired session): oauth2-proxy's response relayed as is by Traefik, `Content-Type: text/plain`, body `Unauthorized`, **no redirect, no JSON, no `request_id`** (D-020). The client relies on the **HTTP status alone**; expected behavior in §8 |
| 401 | **Bearer token required** ("option 2" phase, D-057, only when `EXTENSION_REQUIRE_BEARER=true`, or always for a `moz-extension://` origin, D-074): request without `Authorization: Bearer <token>` (hence authenticated by the session cookie), or with several `Authorization` headers. Checked after the identity, before the origin and before the body is read, on all three routes; **JSON with `request_id`** (unlike oauth2-proxy's 401); audit line `bearer_required`. Expected behaviour: sign in from the extension (option 2), then resend once |
| 403 | **Identity missing** (phase 2 bis, D-035; since D-057, `X-Auth-Request-User` alone, the e-mail is no longer required): `X-Auth-Request-User` header missing, empty, or made only of control, format or white-space characters. Refused before the body is read, on all three routes (`/version` included); JSON with `request_id`; audit line `forbidden` (analyze and pseudonymize). Does not happen for a normally signed-in user: oauth2-proxy always sets these headers. Expected behaviour: do not retry; offer to sign in again, then to contact the administrator with the `request_id` |
| 403 | **Origin refused** (phase 3, D-054, §8.1): `POST` without an `Origin` header, or with an origin absent from `EXTENSION_ALLOWED_ORIGINS`; `GET /version` with a present but not allowed origin; several `Origin` headers. Checked after the identity, before the body is read; JSON with `request_id`; audit line `origin_refused` (analyze and pseudonymize). Expected behaviour: do not retry; contact the administrator with the `request_id` (extension identifier to allow) |
| 403 | **Token client refused** (EXT-80, D-077): the request carries a bearer token (verified by oauth2-proxy: signature, issuer, audience, expiry) obtained by a client absent from `EXTENSION_ALLOWED_AZP`: the `azp` claim (Keycloak, Entra ID v2.0), or `appid` (Entra ID v1.0), missing, unreadable, or both present and different. Checked after the token, before the origin and before the body is read; also on `GET /version` and the documents API; JSON with `request_id`; audit line `client_refused`. Expected behaviour: do not retry; contact the administrator (extension client to allow) |
| 404 | `ENABLE_EXTENSION_API=false` (standard FastAPI response `{"detail":"Not Found"}`, identical to today) |
| 413 | Body beyond the cap (at the edge by Traefik, otherwise by the application), or `text` beyond `MAX_TEXT_CHARS` |
| 415 | `Content-Type` other than `application/json` (also protects against cross-site form posts, §6) |
| 422 | Well-formed but non-conforming body: missing field, wrong type, unknown field, empty text, unknown or malformed theme |
| 429 | Text analysis queue full (application, `Retry-After` header), or Traefik rate limiting (Traefik's plain-text response, `Retry-After` and `X-Retry-In` headers, **no** JSON body or `request_id`) |
| 503 | `presidio-analyzer` unreachable, failing, or `MAX_TEXT_ANALYSIS_SECONDS` exceeded (waiting included); a supervision alert is sent |
| 500 | Unexpected error: generic message, details in the logs under the same `request_id` |

Note: the document flow answers 502 when Presidio is unavailable. The v1 routes answer **503**, which is more accurate and easier for a retrying
client to handle (D-005).

### 3.1 Expected client behaviour, per status code (phase 2 bis review)

Formats **measured** through the stack on 2026-10-05 (Traefik 3.7.13, oauth2-proxy 7.15.5). Only the **application**'s responses carry JSON
with a `request_id`; Traefik's and oauth2-proxy's do not: the client relies on the **HTTP status code**, never on the body.

| Code | Emitted by | Body | Client behaviour |
|---|---|---|---|
| 200 | application | JSON (§2) | — |
| 400, 415, 422 | application | JSON `detail` + `request_id` | The client's own error: do not retry; log the `request_id` (never the text) |
| 401 | oauth2-proxy | `Unauthorized` (plain text) | No or expired session: do not retry in a loop, offer to open the sign-in page (§8), then resend once |
| 401 | application | JSON `detail` + `request_id` | Bearer token required (`EXTENSION_REQUIRE_BEARER=true`, D-057): sign in from the extension, then resend once |
| 403 | oauth2-proxy | `Forbidden` (plain text) | Invalid, expired or wrong-audience token (option 2, `bearer_token_login_fallback=false`): renew the token once, then sign in again |
| 403 | application | JSON `detail` + `request_id` | Identity missing (D-035) or origin refused (D-054): do not retry; offer to sign in again, then to contact the administrator with the `request_id`. The two cases differ only by their (translated) `detail`: the client does not need to tell them apart |
| 404 | application | JSON `{"detail":"Not Found"}`, no `request_id` | API disabled (`ENABLE_EXTENSION_API=false`) or unknown path: tell the user the server does not offer the API |
| 405 | application | JSON `{"detail":"Method Not Allowed"}`, no `request_id` | Client bug (wrong method) |
| 413 | Traefik **or** application | Traefik: `Request Entity Too Large` (plain text, no `Content-Type`); application: JSON + `request_id` | Text too long: the client checks `max_text_chars` itself (code points, `GET /version`) before sending; do not resend as is |
| 429 | application **or** Traefik | Application: JSON + `request_id`, `Retry-After: 1` (queue full); Traefik: plain text, `Retry-After` and `X-Retry-In` (per-user rate, §7) | Retry **once** after `Retry-After` seconds, then give up and tell the user |
| 500 | application | JSON `detail` + `request_id` | Do not retry automatically; show the `request_id` for the administrator |
| 502, 504 | Traefik | plain text | Application unreachable or stopped: retry later, without a loop |
| 503 | application | JSON + `request_id`; `Retry-After: 1` (time limit exceeded, `outcome` `timeout`) or `Retry-After: 5` (analyzer unreachable) | Retry **once** after `Retry-After`, then tell the user |

In **every** failure case the text has not been pseudonymized: the extension must **never** send the original text to the AI service as a
silent fallback (doctrine: a false negative is worse than a false positive).

What a client cannot learn from the API and must take from its configuration: the server URL, the allowance of its identifier (§8.1), the sign-in URL (§8), Traefik's rate limits
(§7, not exposed by `/version`).

## 4. Limits and environment variables

All declared in `docker-compose.yml` and in `env.fr.example` / `env.en.example`.

| Variable | Default | Justification |
|---|---|---|
| `ENABLE_EXTENSION_API` | `false` | New feature disabled by default (`CLAUDE.md` §3). |
| `ENABLE_DOCUMENTS_API` | `false` | `/api/v1/documents` routes of the Documents tab (§2.4, D-068). Requires `ENABLE_EXTENSION_API` and `ENABLE_EXTENSION_OIDC` (otherwise startup fails). Token always required on these routes. Finalization body capped at 128 KiB (`MAX_JSON_BODY_BYTES`, equal to the Traefik `docs-bodylimit` label). |
| `ENABLE_MANUAL_TERMS`, `MAX_MANUAL_TERMS`, `MAX_TERM_CHARS`, `MAX_TERM_OCCURRENCES_SHOWN` | `false`, `50`, `200`, `2000` | Search of a text the agent adds to a DOCX or a CSV (§2.4 `…/terms`, D-092): flag (also the web route `/api/terms/{job_id}`, Traefik router `app-terms`, body of 8 KiB at most); texts per document; length of a text; occurrences highlighted one by one (beyond, masked too and counted, never refused; measured cost: `benchmarks/documents/manual_terms_cost.py`). |
| `MAX_TEXT_CHARS` | `20000` | Measured on 2026-10-02 on the VM (analyzer alone, no theme, median of 5 calls): 0.29 s at 10,000 characters, **0.71 s at 20,000**, 2.7 s at 50,000 (worse than linear). The analyzer has **a single worker** shared with the document flow: 20,000 characters keep the wait a text request imposes on a document batch under one second. A typical prompt is under 5,000 characters. |
| `MAX_TEXT_ANALYSIS_SECONDS` | `10` | Total time of a request (queue wait included), and the timeout of the HTTP call to Presidio. About 14 times the time measured at the size cap: covers waiting behind a document batch (at most 8,000 characters, about 0.25 s) without leaving an interactive client hanging. |
| `MAX_TEXT_CONCURRENCY` | `1` | Number of text analyses **in progress** at once. The analyzer handles requests one at a time; more than one text analysis in flight speeds nothing up and lengthens the wait of document batches. With 1, a document batch waits for at most one text analysis (under 1 s at the cap). |
| `ENABLE_EXTENSION_OIDC`, `EXTENSION_OIDC_ISSUER`, `EXTENSION_OIDC_AUDIENCE` | `false`, empty, empty | The extension's own OIDC token, verified by oauth2-proxy (issuer, signature, exact audience, expiry): [`extension-oidc.en.md`](./extension-oidc.en.md) (D-057). |
| `EXTENSION_REQUIRE_BEARER` | `false` | `true` (production): any request without a bearer token is refused (401 `bearer_required`), the session cookie no longer opens the API. Requires `ENABLE_EXTENSION_OIDC=true` (otherwise startup fails). |
| `EXTENSION_ALLOWED_ORIGINS` | empty | `chrome-extension://<32-letter a-p identifier>` or `moz-extension://<UUID pinned by the policy, lowercase>` origins allowed on `/api/v1/`, comma-separated (phase 3, D-054; Firefox, D-074; §8.1). Empty: every analysis refused (403). Malformed entry, or a `moz-extension://` origin without `ENABLE_EXTENSION_OIDC=true`: startup fails. |
| `EXTENSION_ALLOWED_AZP` | empty | Clients allowed to obtain the extension's token (`azp`, or `appid` of an Entra ID v1.0 token), comma-separated (EXT-80, D-077). Checked whenever a request carries a token and `ENABLE_EXTENSION_OIDC=true`. Empty with a required token (`EXTENSION_REQUIRE_BEARER=true` or a listed Firefox origin): startup refused; empty otherwise: every request with a token is refused (403, startup warning). Malformed entry: startup refused |
| `MAX_TEXT_QUEUE` | `8` | Text requests allowed to **wait** for their turn. Beyond: immediate 429. Bounds the memory held by waiting requests (at most 8 bodies of 244 KiB). |

Body cap, **derived** and not separately configurable (D-006):

```
MAX_TEXT_BODY_BYTES = 12 × MAX_TEXT_CHARS + 4096 = 244096 bytes (238 KiB) by default
```

- **12 bytes per code point** cover the worst JSON encoding case: a character outside the BMP escaped as two `\uXXXX` sequences (12 bytes),
  as produced by a client that escapes all non-ASCII (Python's `json.dumps` default). A raw UTF-8 character is at most 4 bytes.
- **4,096 bytes** for the JSON envelope (`{"text":…,"theme":…}`, whitespace, theme name of at most 64 characters).
- The cap is applied **in the application** (stream reading interrupted beyond it, without reading everything) **and at the edge** by Traefik
  (`maxRequestBodyBytes=244096` on the dedicated router). **Both values must stay equal**; if `MAX_TEXT_CHARS` changes, the Traefik label must be
  recomputed (comment next to the label, as for `MAX_UPLOAD_MB`).
- The existing global cap (`MAX_REQUEST_BODY_BYTES`, 27 MiB) stays in place but is much wider; the v1-specific cap is checked in their own code (D-006).

## 5. Logging and audit

- **Separate audit log**: `/data/audit/audit-extension.log` (same directory, same JSON-per-line format, same 10 MiB × 10 rotation, independent
  rotation). Prompt events, potentially very frequent, thus cannot evict the document history from `audit.log` (D-007). `GET /api/audit` keeps
  reading `audit.log` only.
- One line per request completed or rejected by the application:

  ```json
  {"timestamp": "2026-10-02T10:00:00+0000", "event": "text_pseudonymize", "request_id": "…", "user": "0a0a0a0a-1111-4111-8111-aaaaaaaaaaaa",
   "theme": "aucun", "text_chars": 61, "entities_found": {"PERSON": 2, "PHONE_NUMBER": 1}, "total_entities": 3,
   "duration_ms": 42, "outcome": "ok"}
  ```

  `user` is the identity provider's `sub` (`X-Auth-Request-User`, D-057 point 9): pseudonymised audit, see
  [`audit-identity.md`](./audit-identity.md).
  `outcome`: `ok`, or a closed category (`forbidden`, `bearer_required`, `origin_refused`, `client_refused`, `too_large`, `invalid`, `busy`, `analyzer_unavailable`, `timeout`, `error`).
- **Never** any text, detected value, placeholder or `mapping`: metadata only (user, types and counts, length, duration, identifier). A test will
  demonstrate it on the audit log **and** on the container logs (`app`, `presidio-analyzer`, Traefik).
- Application logs: one line per request (`request_id`, route, status, duration, number of entities).
- Prometheus metrics: request counter per route and outcome, duration histogram (closed categories, no user data).

## 6. Threat model (summary)

| Threat | Countermeasure |
|---|---|
| Unauthenticated access | Existing `oidc-auth` chain. Bypassing Traefik from a neighboring container: gateway secret (401). |
| Identity spoofing through headers | `forwardAuth` deletes then sets `X-Auth-Request-*` from oauth2-proxy's response (checked in Traefik 3.7 code, `pkg/middlewares/auth/forward.go`). |
| Cross-site request (CSRF) with the session cookie | `Content-Type: application/json` required (415 otherwise): a cross-site form cannot send it, and a cross-site `fetch` with that type triggers a CORS preflight the server refuses (no CORS headers, no allowed origin). `SameSite=Lax` cookie on top. |
| Another browser extension using the session cookie (option 3, phase 3) | An extension holding a host permission on the server gets the cookie with its requests (`Sec-Fetch-Site: none`, observed): `EXTENSION_ALLOWED_ORIGINS` allow-list, `Origin` required on `POST` (§8.1). An extension cannot forge the `Origin` header with `fetch` (forbidden header); a bypass through other browser APIs is to be tested by the penetration test. |
| Giant input | Body cap at the edge and in the application (reading interrupted), `MAX_TEXT_CHARS`, maximum duration. |
| Malicious JSON (deep nesting, duplicates) | Pydantic's JSON parser, bounded by the body cap; strict schema, unknown fields refused. |
| Tricky Unicode (lone surrogates, zero-width, NFD, non-breaking spaces, bidirectional controls) | Lone surrogates rejected. The others are accepted, then normalized before detection with a position map (D-014, phase 2): offsets and pseudonymization refer to the text received, inner invisible characters included. The text is never written to a log, so no visual log spoofing risk. |
| Denial of service, starving the document flow | Per-user rate limiting at the edge; bounded queue and a single text analysis at a time in the application; maximum duration. Document processing no longer blocks the event loop since phase 2 (EXT-07, D-019: dedicated thread). |
| Empty or missing identity | 403 before the body is read (D-035, phase 2 bis): no request is served or audited under an empty or shared identity. A bearer token without `sub` passes oauth2-proxy without identity header (observed): refused here. |
| Token of another application of the same issuer, expired, badly signed, from another issuer (option 2) | Verified by oauth2-proxy, exact audience (`EXTENSION_OIDC_AUDIENCE`), 403 without falling back to the cookie; proven end to end with real tokens (D-057, [`extension-oidc.en.md`](./extension-oidc.en.md) §3). |
| Stolen extension token used on the web interface | `Authorization` dropped before `oidc-auth` on the web routers: the token opens `/api/v1/` only. 5-minute lifetime, no refresh token, never logged (checked). |
| Client weakening detection | No threshold, entity or recognizer parameter; unknown fields refused (422); unknown theme refused. |
| Enumeration (themes, users) | Themes are public to an authenticated user (`/version`). No other user's data is reachable: no state, no job identifier. |
| Leak through logs or audit | Metadata only, demonstrated by test (§5). `Cache-Control: no-store` on every response (existing security headers). |
| Leak through the response | The `pseudonymize` response contains the originals by necessity: it only goes to the authenticated user who sent the text, over TLS. Nothing is kept server-side. |
| Forged placeholder in the input text | No-collision rule (§2.3, rule 5): a placeholder present in the input is never reused, restoration stays unambiguous. |

Tests to defer to the external pentest: rate limiting bypass (session rotation, `X_Auth_Request_User` header aliases), header injection across
the Traefik → oauth2-proxy chain, behavior under real multi-user load, JSON parser robustness against fuzzing corpora, timing attacks on the
gateway secret from the internal network.

## 7. Dedicated Traefik router

```
traefik.http.routers.app-text.rule=Host(`${APP_DOMAIN}`) && PathPrefix(`/api/v1/`)
traefik.http.routers.app-text.priority=100
traefik.http.routers.app-text.middlewares=oidc-auth,text-ratelimit,text-bodylimit,gateway-secret@file
traefik.http.middlewares.text-ratelimit.ratelimit.average=60
traefik.http.middlewares.text-ratelimit.ratelimit.period=1m
traefik.http.middlewares.text-ratelimit.ratelimit.burst=20
traefik.http.middlewares.text-ratelimit.ratelimit.sourcecriterion.requestheadername=X-Auth-Request-User
traefik.http.middlewares.text-bodylimit.buffering.maxRequestBodyBytes=244096
traefik.http.middlewares.text-bodylimit.buffering.memRequestBodyBytes=244096
```

- **Rate**: 60 requests per minute per user, burst of 20. A sent prompt costs one or two requests (`analyze` then `pseudonymize`, or `pseudonymize`
  alone); sustained interactive use rarely exceeds one send every 2 seconds. More than file uploads (5/min), less than previews (120/min).
  Starting values, to be revisited after the latency benchmark (step E).
- **Per-user key rather than per IP** (D-008): a per-IP key penalizes every user behind the same NAT or corporate proxy. Checked in Traefik 3.7's
  documentation and code:
  - `sourceCriterion.requestHeaderName` groups requests by header value (mutually exclusive with `ipStrategy`);
  - `forwardAuth` sets the `authResponseHeaders` on the forwarded request **after deleting** any client-supplied value. The following middlewares in
    the chain therefore see the authenticated identity: `text-ratelimit` must come **after** `oidc-auth`;
  - if the header is missing, the extracted value is an empty string: all such requests share one bucket (no error on Traefik's side; since
    phase 2 bis the application then refuses them with 403, D-035). `X-Auth-Request-User` is chosen
    over `X-Auth-Request-Email` because oauth2-proxy fills it from the user identifier, whereas the email address may be missing from the token
    Checked on 2026-10-12 (D-057): it is the `sub`, for a session as for a bearer token, and the cookie and token of one agent share a
    bucket (`e2e_extension_oidc.py ratelimit`).
  - Checked end to end in phase 2 (`benchmarks/results/multi-user-20261005T061725.md`: two accounts, same IP, separate buckets).
- **Body cap**: `buffering` keeps the whole body in memory up to `memRequestBodyBytes`; at the 238 KiB cap, the disk buffer is never used.

**Documents (D-068)**: two more routers, above `app-text` and without `strip-authorization` (the token is the authentication):
`app-docs-upload` (`POST /api/v1/documents` only: `upload-bodylimit`, equal to `MAX_REQUEST_BODY_BYTES`, and 5 uploads per minute and
per user, burst 10, like the web interface) and `app-docs` (the rest of `/api/v1/documents/`: 120 requests per minute and per user,
burst 150, like the previews, and a 128 KiB body, equal to `MAX_JSON_BODY_BYTES`). Alignment test: `app/tests/test_documents_api.py`.

## 8. Authentication of the extension

**Phase 2 (D-010, option 1; D-020)**: the `/api/v1/` router no longer uses `oauth2-errors`. An unauthenticated request gets oauth2-proxy's
**401**, relayed as is: plain text body `Unauthorized`, no redirect. The body is **not** JSON: only the status matters. `oidc-auth` and the
gateway secret are still required; the other routes (web interface) keep the redirect to the sign-in page.

What the client must do on a 401: not retry in a loop; offer the user to **open the Obfusk8 sign-in page** in a tab
(`https://<domain>/oauth2/start?rd=%2F`), then send the request again once the session is open. No text was analyzed or kept by the server.

**Phase 3 (D-054)**: the **prototype** uses **option 3** of D-010: oauth2-proxy's session cookie (`_oauth2_proxy`, `Secure`,
`HttpOnly`, `SameSite=Lax`) rides along with the extension's requests thanks to its host permission. Observed on 2026-10-07 (Chromium,
side panel): cookie sent with `fetch(…, {credentials: "include"})`, `Sec-Fetch-Site: none`, no CORS response needed; cookie settings
unchanged. The client signs in by opening `/oauth2/start?rd=%2F` in a tab; the session lasts `cookie_expire` (1 h), then 401. **Option 2**
(an OIDC token of the extension's own) is **mandatory for production** (D-045 §C point 18). Option 4 (Obfusk8's own API tokens) remains
ruled out.

**"Option 2" phase (D-057)**: the extension sends its own access token (`Authorization: Bearer`, no cookie), verified by oauth2-proxy
(`ENABLE_EXTENSION_OIDC=true`); an invalid token gets a plain-text **403** (no fallback to the cookie); with
`EXTENSION_REQUIRE_BEARER=true` (production), a request without a token gets a **401 JSON** `bearer_required`. Details, proofs and
provider configuration: [`extension-oidc.en.md`](./extension-oidc.en.md).

### 8.1 Extension origin (phase 3, D-054 point 6)

With the session cookie, **any** browser extension holding a host permission on the server could call the API as the user. The server
therefore accepts only the origins listed in `EXTENSION_ALLOWED_ORIGINS`:

| Request | `Origin` absent | `Origin` present, not allowed | `Origin` allowed |
|---|---|---|---|
| `POST /api/v1/text/analyze`, `/pseudonymize` | 403 | 403 | served |
| `GET /api/v1/version` | served | 403 | served |

- What the client sends: nothing more; Chrome itself sets `Origin: chrome-extension://<identifier>` on a `POST` from an extension page,
  and none on a `GET` (observed). A non-browser client (benchmarks) sends the lab extension's `Origin`.
- Exact comparison (lowercase, no trailing slash); several `Origin` headers: refused. The web interface's origin (`https://<domain>`) is
  refused: the interface does not call the API.
- Checked after the identity (D-035), before the body is read; 403, JSON with `request_id`, audit `origin_refused`.
- This is **not** authentication (a non-browser client forges `Origin`): the rule protects a user's session against the other extensions
  of **their** browser. Reviewed for tokens (D-057): **kept** as is, defence in depth at no cost
  ([`extension-oidc.en.md`](./extension-oidc.en.md) §5).
- **Firefox** ("Firefox" phase, D-074): Firefox sends `Origin: moz-extension://<UUID>`, a UUID drawn at random at each installation
  **unless** the enterprise policy pins it (preference `extensions.webextensions.uuids`, with
  `extensions.webextensions.keepUuidOnUninstall`). Observed on Firefox ESR 153 and 162 (2026-12-20): with the host permission, `POST` with
  `Origin: moz-extension://<pinned UUID>`, `GET` without `Origin`, like Chrome. Rule:
  - the **pinned** UUID is listed exactly like a Chrome identifier (`moz-extension://` followed by the lowercase UUID, without braces or
    trailing slash); any other UUID (another installation, a UUID changed in `about:config`) is refused (403);
  - a request whose `Origin` is `moz-extension://…` must carry a token (`Authorization: Bearer`), **whatever**
    `EXTENSION_REQUIRE_BEARER` says: 401 `bearer_required` otherwise (the Firefox builds are OIDC only);
  - the server refuses to start if a `moz-extension://` origin is listed without `ENABLE_EXTENSION_OIDC=true` (without token
    verification by oauth2-proxy, a forged `Bearer` header with the cookie would pass);
  - Chrome rule unchanged.

## 9. Open decisions

- Source of `presidio_version` (D-013): still `null`, Presidio's REST API not exposing its version; the analyzer's **declared** versions
  enter `detection_config` (phase 2 bis).
- Type kept on an overlap (D-031): in the detection backlog (`docs/BACKLOG-detection.md`), current rule unchanged (§2.3).
- Extension authentication: option 3 for the prototype (phase 3, D-054); **option 2 mandatory before production** (§8), done on the
  server side and tested in the lab (D-057); the configuration at the establishment's provider remains (EXT-68).
