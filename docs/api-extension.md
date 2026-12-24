# API texte pour l'extension de navigateur — contrat v1

> English version: [`api-extension.en.md`](./api-extension.en.md).
> Statut : **implémenté** (phase 1), complété en phase 2 (normalisation D-014, 401 sans redirection D-020) et en phase 2 bis
> (403 sur identité absente D-035, empreinte D-030). Relu de bout en bout du point de vue d'un client le 2026-10-05 (§3.1).
> Phase 3 (D-054) : origine de l'extension exigée (§8.1), authentification du prototype par le cookie de session (§8).
> Phase « option 2 » (D-057) : jeton OIDC propre à l'extension (§8), identité = `sub` (`X-Auth-Request-User` seul), 401 `bearer_required`.
> Les raisons de chaque choix sont dans [`DECISIONS.md`](./DECISIONS.md).

## 1. Objet

Permettre à une future extension de navigateur d'envoyer un **prompt** (texte libre) au serveur Obfusk8 avant qu'il parte vers un service d'IA,
pour y **détecter** les données sensibles, ou les **pseudonymiser** (remplacement par des marqueurs réversibles côté client).

Principes, hérités de la doctrine du projet :

- **Même moteur que le flux documents** : mêmes thèmes, mêmes seuils, même normalisation, même propagation des valeurs. Une seule étape en
  plus, propre à l'API texte (EXT-46, D-064) : les **indices de noms** (`app/name_hints.py`) pour les noms tapés en minuscules (prénoms de
  la liste INSEE et mots de contexte, sur la copie analysée, longueur conservée) ; le flux documents ne l'a pas.
- **Aucun paramètre client ne peut affaiblir la détection** : pas de seuil, pas de liste d'entités désactivables, pas de reconnaisseur fourni par le client.
  Tout champ inconnu est rejeté (422).
- **Sans état** : rien sur disque, rien conservé au-delà de la requête, pas d'endpoint de restauration.
- **La révision humaine reste obligatoire** : l'API ne peut pas l'imposer elle-même. Elle incombe à l'extension, qui devra montrer à l'utilisateur
  ce qui est détecté et lui permettre de corriger avant envoi (phase ultérieure, décision D-011).
- **Désactivée par défaut** : `ENABLE_EXTENSION_API=false`. Les routes n'existent alors pas (404, réponse identique à celle d'aujourd'hui).

## 2. Points d'accès

Préfixe versionné **`/api/v1/`** (D-001). Une incompatibilité future prendra la forme d'un nouveau préfixe `/api/v2/` ; l'extension compare aussi
`api_version` (majeure.mineure) renvoyé par `GET /api/v1/version`. **Règle de version** (D-041) : jusqu'à la première publication, le contrat
évolue librement et `api_version` reste `1.0` ; après, tout changement visible par un client fait évoluer `api_version` (mineure si compatible,
majeure et nouveau préfixe sinon).

| Méthode | Chemin | Rôle |
|---|---|---|
| `GET` | `/api/v1/version` | Version de l'API et de la configuration de détection, thèmes disponibles, plafond de taille |
| `POST` | `/api/v1/text/analyze` | Détection : liste des entités avec leurs positions |
| `POST` | `/api/v1/text/pseudonymize` | Texte pseudonymisé et table de correspondance |
| `POST` | `/api/v1/documents` | Documents (D-068, §2.4) : dépôt d'un fichier, détection, données de révision |
| `GET`, `DELETE` | `/api/v1/documents/{job_id}` | Révision (onglet rechargé) ; annulation d'une révision ou effacement d'un résultat |
| `GET` | `/api/v1/documents/{job_id}/pages/{n}`, `…/images/{i}` | Aperçu d'une page (PDF, image) ; image d'un DOCX |
| `POST` | `/api/v1/documents/{job_id}/finalize` | Génération du fichier final selon la révision |
| `GET` | `/api/v1/documents/{job_id}/result`, `…/result/pages/{n}` | Fichier final (effacé au premier téléchargement complet) ; aperçu de ses pages |

Toutes les routes passent par la chaîne existante : Traefik → `oidc-auth` (oauth2-proxy) → limitation de débit → plafond de corps →
`gateway-secret@file` → application. Elles ont leur **propre routeur Traefik** (§7), sans `oauth2-errors` depuis la phase 2 (§8).

### 2.1 `GET /api/v1/version`

Réponse 200 :

```json
{
  "api_version": "1.0",
  "detection_config": "3f1c9a0b7e2d4c55",
  "analyzer_language": "fr",
  "analyzer_recognizers": "a41c07d29e5b3f18",
  "presidio_version": null,
  "themes": [
    {"key": "compta", "label": "Comptabilité"},
    {"key": "it", "label": "IT / Infrastructure"},
    {"key": "medical", "label": "Médical"}
  ],
  "max_text_chars": 20000
}
```

- `detection_config` : empreinte (SHA-256 tronquée à 16 caractères hexadécimaux) calculée au démarrage sur le contenu canonique des thèmes,
  des reconnaisseurs communs, des reconnaisseurs propres à l'API texte, de `DEFAULT_SCORE_THRESHOLD`, de la langue d'analyse et, depuis la
  phase 2 bis (D-030), des **versions** de ce qui façonne le résultat hors configuration : version de la normalisation Unicode
  (`NORMALIZATION_VERSION`), version des autres étapes de détection du code (`DETECTION_PIPELINE_VERSION` : majuscules, tirets,
  découpage en blocs, propagation D-012, fusion des chevauchements D-004 ; 2 depuis EXT-46), version des indices de noms
  (`name_hints.VERSION` : règles et empreinte de la liste de prénoms, D-064), versions **déclarées** de presidio-analyzer, de spaCy et du
  modèle français (`app/analyzer_versions.json`, que la construction de l'analyseur vérifie contre ce qui est installé).
  Elle change dès qu'un de ces éléments change. Changement compatible : même champ, même format, plus sensible. L'extension peut l'afficher ou la journaliser pour savoir avec quelle configuration un texte a été vérifié.
- `analyzer_recognizers` : empreinte (16 caractères hexadécimaux) de la liste des reconnaisseurs effectivement chargés par `presidio-analyzer`
  pour la langue d'analyse, interrogée au premier appel puis mise en cache ; `null` si l'analyseur ne répond pas (D-013).
- `presidio_version` : toujours `null` pour l'instant, l'API REST de Presidio n'exposant pas sa version (D-013).
- `label` : libellé dans la langue `UI_LANG` du serveur (`app/i18n/themes.json`).

### 2.2 `POST /api/v1/text/analyze`

Requête (`Content-Type: application/json`, encodage UTF-8) :

```json
{"text": "Bonjour, je suis Camille Martin, joignable au 06 12 34 56 78.", "theme": "medical"}
```

| Champ | Type | Règle |
|---|---|---|
| `text` | chaîne | Obligatoire, au moins 1 caractère, au plus `MAX_TEXT_CHARS` points de code (au-delà : 413). Surrogate UTF-16 isolée : rejetée. |
| `theme` | chaîne ou `null` | Facultatif. Clé d'un thème existant (`GET /api/v1/version`). Thème inconnu : **422**, jamais un repli silencieux sur « aucun thème ». Absent ou `null` : `DEFAULT_SCORE_THRESHOLD`, comme le flux documents sans thème. |

Tout autre champ (par exemple `score_threshold`, `entities`, `ad_hoc_recognizers`) est rejeté en 422.

Réponse 200 :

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

- **Positions sur la chaîne reçue telle quelle**, données deux fois (D-002) : en points de code Unicode (`start`/`end`, indexation Python)
  et en unités UTF-16 (`start_utf16`/`end_utf16`, indexation JavaScript : `text.slice(start_utf16, end_utf16)`). Les deux diffèrent dès qu'un caractère
  hors du plan multilingue de base (émoji, certains idéogrammes) précède l'entité. `end` est exclusif.
- Avant détection, le serveur normalise le texte (D-014) : caractères de format supprimés (largeur nulle, contrôles bidirectionnels, trait d'union
  conditionnel), espaces spéciales et caractères de contrôle remplacés par une espace, ligatures développées, apostrophes typographiques,
  recomposition NFC, puis majuscules et tirets typographiques comme avant. **Les positions renvoyées portent toujours sur le texte reçu** :
  une valeur qui contient un caractère invisible est renvoyée avec lui (« Camille\u200bMartin » couvre aussi le caractère de largeur nulle),
  elle n'est jamais coupée en deux. Un caractère invisible juste avant ou juste après une valeur n'en fait pas partie.
- Les entités sont triées par `start`, puis par `end`. **Elles peuvent se chevaucher** (deux reconnaisseurs sur le même passage) : le client ne doit pas
  supposer des intervalles disjoints.
- Les entités incluent celles trouvées par **propagation** : toute autre occurrence exacte d'une valeur déjà détectée est signalée aussi (D-012).
- **Pas de score** (D-003) : les scores de Presidio ne sont pas calibrés ; un client qui filtrerait dessus créerait des faux négatifs.
- Types d'entités : ceux de Presidio et des thèmes (`PERSON`, `LOCATION`, `EMAIL_ADDRESS`, `PHONE_NUMBER`, `DATE_TIME`, `PATIENT_ID`, `FR_NIR`…),
  plus ceux propres à l'API texte, actifs quel que soit le thème (`app/themes/extension/`) : `SECRET` (clés privées PEM, JWT, URI avec identifiants,
  affectations `password`/`token`/`secret`/`api_key`, en-têtes `Authorization`, clés AWS, Google Cloud, Azure, GitHub, GitLab, Slack, Telegram,
  Stripe). Depuis la phase 2, `CREDIT_CARD`, `FR_NIR` (EXT-08) et `EMAIL_ADDRESS` quel que soit le domaine, y compris interne (EXT-23),
  sont détectés par les reconnaisseurs communs à tous les flux (`app/themes/common.json`), documents compris. Le client doit traiter
  tout type inconnu comme sensible.

### 2.3 `POST /api/v1/text/pseudonymize`

Requête : identique à `analyze`.

Réponse 200 :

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

Règles :

1. **Détection identique à `analyze`** (même texte, même thème : mêmes entités).
2. **Chevauchements** : les entités qui se chevauchent sont fusionnées en un seul passage remplacé (l'union des intervalles). Le type retenu est celui
   de l'entité la plus longue ; à égalité, `SECRET` l'emporte, puis l'ordre alphabétique (règle déterministe, D-004).
3. **Une même valeur reçoit le même marqueur dans tout le texte.** La clé est la valeur originale exacte (sensible à la casse) : « Camille Martin »
   et « CAMILLE MARTIN » reçoivent deux marqueurs distincts, ce qui garantit une restauration exacte.
4. **Format du marqueur** : `⟦TYPE_N⟧`, avec `⟦` (U+27E6) et `⟧` (U+27E7), `TYPE` le type d'entité, `N` un entier commençant à 1 par type (D-004).
   Ces crochets n'apparaissent pratiquement jamais dans un texte ordinaire ni dans du code.
5. **Aucune collision** : si un marqueur candidat figure déjà dans le texte reçu, le numéro suivant est utilisé. Un marqueur de `mapping` n'apparaît
   donc dans le texte renvoyé **que** là où le serveur l'a placé.
6. **Restauration côté client** : remplacer chaque `placeholder` par son `original` dans la réponse du service d'IA. Le serveur ne conserve rien ;
   il n'existe pas d'endpoint de restauration.
7. `mapping` est trié par ordre de première apparition dans le texte. **Il contient les données sensibles en clair** : l'extension doit le garder
   en mémoire seulement le temps de la conversation, jamais dans un stockage persistant ni dans des journaux.

### 2.4 Documents : `/api/v1/documents` (D-068)

Onglet « Documents » de l'extension : le **flux documents existant** (même détection, mêmes règles, même fil de traitement, mêmes
quotas, même journal d'audit que l'interface web), exposé en JSON. Drapeau `ENABLE_DOCUMENTS_API` (désactivé par défaut ; exige
`ENABLE_EXTENSION_API` et `ENABLE_EXTENSION_OIDC`). Code : `app/documents_api.py`.

**Contrôles, dans cet ordre, sur toutes les routes** : identité (403 `forbidden`), **jeton d'accès toujours exigé** (401
`bearer_required`, laboratoire compris, quelle que soit la valeur d'`EXTENSION_REQUIRE_BEARER` : une requête authentifiée par le cookie
est refusée), client du jeton (403 `client_refused`, `EXTENSION_ALLOWED_AZP`, D-077), `Origin` (§8.1 : exigée et autorisée sur `POST` et `DELETE` ; vérifiée si présente sur `GET`, 403 `origin_refused`), puis
lecture du corps. Un `job_id` mal formé, inconnu, expiré **ou appartenant à un autre utilisateur** reçoit la même réponse 404
(`Job introuvable ou expiré`), sans rien modifier. Toutes les réponses : `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`,
`Content-Security-Policy: default-src 'none'`, en-tête `X-Request-ID`. Erreurs : JSON `{"detail": …, "request_id": …}`, message traduit
(`UI_LANG`) ; les erreurs du flux documents gardent leur code et leur message (413 taille, 400 type ou fichier illisible, 429 quota par
utilisateur avec `Retry-After`, 503 plafond global ; 400 pour un PDF dont le coût estimé dépasse `MAX_PDF_ANALYSIS_CHARS` (400 000 par
défaut, environ 120 pages denses ou 50 pages numérisées, avec la proposition de le découper), EXT-75, D-069, D-093, ou dont une page numérisée n'a pas pu être lue par l'OCR ou l'a été de façon insuffisante, D-071, le message nommant la page ; 400 pour une image lue de façon insuffisante et pour un PDF hors délai, avec la proposition de le découper, D-072).

**`POST /api/v1/documents`** — `multipart/form-data` : `file` (obligatoire) et `theme` (facultatif ; clé d'un thème de
`GET /api/v1/version`, 422 sinon). Tout autre champ : 400. Taille `MAX_UPLOAD_MB`, antivirus, type déterminé par le contenu, quota
**commun avec l'interface web** (`MAX_PENDING_JOBS_PER_USER`, `MAX_PENDING_JOBS`). **Analyse en arrière-plan** (passe finale, lot 2) :
taille, identité et quota sont contrôlés tout de suite (refus dans la réponse au dépôt) ; sinon **202**
`{"job_id": "<32 hex>", "state": "analysing"}`, et l'analyse (antivirus, type, détection) tourne dans un processus fils arrêté à
l'échéance (`MAX_DETECTION_SECONDS`, 300 s, plus `DETECTION_KILL_MARGIN_SECONDS`, 10 s ; D-093). Les analyses passent chacune à son tour
(`MAX_CONCURRENT_ANALYSES` à la fois, une seule par utilisateur). Le client interroge
`GET /api/v1/documents/{job_id}` (l'extension : chaque seconde) : `{"job_id", "state": "analysing"}` tant qu'elle tourne (avec
`?progress=1`, D-093 : `{"job_id", "state": "analysing", "progress": {"queued": <booléen>, "page": <entier>, "pages": <entier>}}`,
`queued` vrai tant que l'analyse attend son tour, `page` sur `pages` la page en cours d'un PDF, 0 et 0 tant qu'elle n'est pas connue ;
sans ce paramètre, exactement les deux champs), puis la
révision ci-dessous (200), ou le refus de l'analyse, **une fois**, avec son statut et son message (400 document illisible ou trop long,
503 antivirus…), après quoi le travail est inconnu (404). `DELETE` pendant l'analyse l'annule (processus arrêté, place libérée,
audit `cancellation`). Révision :

```json
{"job_id": "<32 hex>", "kind": "pdf", "theme": null, "expires_in_seconds": 900, "unlocated": {},
 "zoom": 2.0, "pages": [[595.0, 842.0]],
 "zones": [{"id": "<12 hex>", "page": 0, "rect": [72.0, 70.1, 160.4, 83.6], "entity_types": ["PERSON"], "group": "<12 hex ou vide>"}]}
```

- **PDF, image** : `pages` = taille de chaque page **en unités de page** (points PDF ; pixels d'une image), `rect` en unités de page,
  origine en haut à gauche ; `zoom` = facteur des aperçus (`pages/{n}` est rendu à `zoom` × la taille de la page). `unlocated` : types et
  nombres de valeurs détectées mais non localisées sur la page (avertissement de l'interface web, EXT-35).
- **PDF** (D-069, EXT-74) : `scanned_pages`, indices des pages lues par l'OCR (pages sans texte exploitable ou couvertes d'images ;
  reconstruites en image à la finalisation) ; `unanalyzed_image_pages`, indices des pages texte qui portent des images insérées non
  lues. Listes croissantes, vides sinon ; absentes pour une image et d'un serveur antérieur. Le client affiche un avertissement pour
  chacune (mêmes textes que l'interface web).
- **Image** (D-073) : `unreadable_image: true` quand l'image n'a aucun texte lisible ; absent sinon (et d'un serveur antérieur). Le
  client affiche la case de confirmation (même texte que l'interface web) et n'envoie la finalisation qu'une fois cochée.
- **DOCX** : `blocks` (`id`, `label`, `text`), blocs non vides dans l'ordre, coupés à `MAX_REVIEW_ROWS` (`truncated`) ; `zones` avec
  `block`, `start`, `end` (points de code) et `start_utf16`, `end_utf16` (unités UTF-16) ; `images` (`index`, `content_type`, `bytes`,
  `previewable`), non masquées par défaut : les images que le document affiche (en ligne, ancrées, tableaux, en-têtes et pieds de
  page, notes, images VML) ; `hidden_images` (EXT-94) : nombre d'images liées au document mais affichées nulle part, ni proposées ni
  gardées dans le fichier final (D-082) ; le client le signale à l'agent quand il n'est pas nul ; absent d'un serveur antérieur.
- **CSV** : `rows` (cellules), coupées à `MAX_REVIEW_ROWS` (`truncated`, `total_rows`) ; `zones` avec `block` = `"ligne:colonne"`.
- `group` : zones d'une même valeur répétée ; l'interface web décoche toutes les zones d'un groupe d'un seul clic.
- Ces données contiennent le texte du document : à garder en mémoire de la page seulement, jamais dans un stockage.

**`GET /api/v1/documents/{job_id}`** — l'état de l'analyse (`{"job_id", "state": "analysing"}`), puis la même révision tant que le
travail est en attente (`JOB_REVIEW_TTL_SECONDS`, 60 min, D-093). `?progress=1` : voir `POST` ci-dessus.
- **DOCX, objets** (D-084) : `objects`, graphiques, SmartArt et autres objets graphiques : `index`, `kind` (`chart`, `smartart`, `other`),
  `location` (étiquette de bloc), `page` (**estimée**, `null` hors du corps), `text`, `zones` (détections de ce texte : `start`, `end`,
  `start_utf16`, `end_utf16`, `entity_types`). Absent d'un serveur antérieur. **Un objet est retiré sauf si le client le conserve.**
- **DOCX, CSV, termes** (D-092) : `term_search`, `true` quand la route `…/terms` ci-dessous répond (`ENABLE_MANUAL_TERMS=true`),
  `false` sinon ; absent d'un serveur antérieur. Le client ne propose l'outil « Masquer partout » que s'il vaut `true`.

**`POST …/terms`** (D-092, DOCX et CSV) — `application/json` strict, `{"term": "<texte sélectionné par l'agent>"}` : le texte voyage
**dans le corps, jamais dans l'URL**. Le serveur cherche toutes ses occurrences dans le document entier (corps, tableaux, en-têtes,
pieds de page, notes ; graphiques et SmartArt à part), sur le texte normalisé comme pour la détection (caractères invisibles, espaces
spéciales, formes décomposées), sans tenir compte de la casse, des accents ni du type de tiret, **en mots entiers** (`_`, `-`,
l'apostrophe et la ponctuation sont des limites). Réponse :

```json
{"term_id": "<12 hex>", "count": 3, "hidden": 1, "objects": [0],
 "occurrences": [{"id": "<12 hex>", "block": 0, "start": 11, "end": 23, "start_utf16": 11, "end_utf16": 23}]}
```

`occurrences` : celles des blocs que la révision montre, `MAX_TERM_OCCURRENCES_SHOWN` (2 000) au plus ; `hidden` : les autres (au-delà de
la coupe `MAX_REVIEW_ROWS` ou de ce nombre), masquées aussi : **aucun nombre d'occurrences n'est refusé** ;
`count` = les deux ; `objects` : index des graphiques et SmartArt où le texte figure (non masqué dedans : les conserver demande la
confirmation de D-084). **Ces occurrences sont exactement celles que la finalisation masque** : le serveur les garde avec le travail,
le client ne renvoie que des identifiants. Le même texte une seconde fois rend le même `term_id`. Refus (400, message traduit, sans
le texte) : texte de moins de deux lettres ou chiffres, de plus de `MAX_TERM_CHARS` caractères, introuvable, plus de
`MAX_MANUAL_TERMS` textes par document, PDF ou image. Drapeau désactivé :
404 comme un travail inconnu. Le texte n'est ni gardé (seulement ses positions) ni journalisé.

**`GET …/pages/{n}`** — aperçu PNG (PDF) ou image d'origine (image) de la page `n`. **`GET …/images/{i}`** — image `i` d'un DOCX
(PNG, JPEG, GIF, BMP jusqu'à `MAX_DOCX_IMAGE_PREVIEW_BYTES` ; sinon 404 « aperçu indisponible »).

**`POST …/finalize`** — `application/json`, strict (champ inconnu, type ou valeur invalide : 400 ; corps de plus de 128 Kio : 413) :

```json
{"excluded": ["<id de zone>"], "manual_zones": [{"page": 0, "rect": [x0, y0, x1, y1]}], "redacted_images": [0]}
```

Les zones détectées sont **masquées par défaut** ; `excluded` liste celles que l'agent a décochées. `manual_zones` (PDF et image
seulement, sinon 400) : rectangles en unités de page, `x0 < x1`, `y0 < y1`, finis, page existante. `redacted_images` (DOCX seulement) :
index des images à remplacer par un carré noir. `kept_objects` et `confirmed_objects` (DOCX, facultatifs, D-084) : index des
objets à conserver, et de ceux dont l'agent a confirmé la conservation ; 400 si un objet conservé porte une détection, ou un texte
ajouté par l'agent (D-092), sans être confirmé, ou si l'index est inconnu (le travail est gardé). `manual_terms` et
`excluded_term_occurrences` (DOCX, CSV, facultatifs, D-092) : les `term_id` gardés par l'agent et les `id` d'occurrences qu'il a
décochées ; un `term_id` inconnu est refusé (400, le travail est gardé), une occurrence inconnue ne décoche rien. Un masquage accepté
qui n'a pas pu être appliqué donne 500 `redaction_incomplete` : rien n'est généré et **le travail revient dans la file** (l'agent garde
sa révision, réessaie ou annule). La réponse porte `removed_objects` (`kind`, `location`, `page`). `image_checked` (booléen strict, facultatif, D-073) : confirmation de l'agent, exigée
quand la révision porte `unreadable_image` (400 sinon, le travail est conservé), ignorée autrement ; un client ne l'envoie que si elle
est demandée. Plafonds : `MAX_EXCLUDED_IDS`, `MAX_MANUAL_ZONES`, `MAX_DOCX_IMAGES` (400, mêmes messages
que l'interface web). Réponse : `job_id`, `kind`, `filename` (`caviarde_<thème>_<8 car.>.<ext>`, convention de l'interface web),
`entities_found`, `total_redactions` (comptés **par zone**, D-073), `manually_excluded`, `manually_added`, `expires_in_seconds` (`FILE_TTL_SECONDS`).

**`GET …/result`** — le fichier final, **à son propriétaire seulement**, `Content-Disposition: attachment`. Il est **effacé dès le premier
téléchargement complet** ; sinon à `DELETE` ou au bout de `FILE_TTL_SECONDS` (10 min). Il est rangé hors de portée de
`/api/download/{job_id}` de l'interface web, qui n'a pas de contrôle de propriétaire (audit 1.18). **`GET …/result/pages/{n}`** — aperçu du
fichier final (PDF, image) avant téléchargement.

**`DELETE …/{job_id}`** — annule une révision (`{"status": "cancelled"}`, place du quota rendue) ou efface un résultat
(`{"status": "deleted"}`). Disponible même si `ENABLE_JOB_CANCEL=false` : l'extension s'en sert à chaque effacement.

**Audit** : `audit.log`, mêmes événements que l'interface web (finalisation, `cancellation`), avec `"channel": "extension"`, plus
`deletion` (résultat effacé avant téléchargement). Aucun nom de fichier ni contenu ; journal applicatif : identifiants, tailles, nombres.

**Délais d'attente** : Traefik 3.7 n'en impose aucun à l'attente de la réponse (`writeTimeout` 0, `responseHeaderTimeout` 0, valeurs
par défaut) ; `readTimeout` (60 s par défaut) borne la **lecture de la requête**, corps compris. Mesures et délai du client : compte rendu
de la phase (`docs/archives/comptes-rendus/phase-documents-report.md`).

### 2.5 Événements de sécurité : `POST /api/v1/events` (passe finale, lot 4 ; D-045 point 36, D-081)

Désactivée par défaut (`ENABLE_SECURITY_EVENTS`, exige `ENABLE_EXTENSION_OIDC`) : la route n'existe pas. Envoyée par le service
d'arrière-plan de l'extension seulement : jeton de l'extension **toujours exigé** (quel que soit `EXTENSION_REQUIRE_BEARER`), client
vérifié (`EXTENSION_ALLOWED_AZP`, D-077), `Origin` de l'extension **exigée**.

Corps (JSON, 512 octets au plus, exactement ces trois champs) :

| Champ | Valeurs |
|---|---|
| `type` | `warned_bypass` (« Continuer quand même » en mode averti), `host_access_removed`, `host_access_restored` (autorisation d'un site, ou du serveur, retirée ou rétablie), `policy_invalid` (stratégie de l'extension invalide) |
| `site` | nom d'hôte seul (`chatgpt.com`), ou `null` ; jamais d'URL, de chemin ni de paramètre |
| `mode` | `guided`, `warned`, `forced` |

Réponses : 201 `{"status":"recorded"}` ; 401 `bearer_required` ; 403 (identité, client, origine) ; 413 (corps trop grand) ; 422
`security_event_invalid` (type inconnu, champ en trop ou absent, site qui n'est pas un nom d'hôte). Un refus n'écrit rien.
Conduite du client : 2xx envoyé ; 401, 429, 5xx ou serveur injoignable : garder et réessayer plus tard (file bornée en `storage.session`,
50 événements, la plus ancienne partant en premier, effacée avec le reste) ; tout autre refus : abandonner l'événement.

**Journal dédié** `AUDIT_DIR/security-events.log`, distinct de l'audit documentaire, une ligne JSON par événement : `timestamp`
(serveur), `event`, `user` (`sub`), `site`, `mode`, `client`, `request_id`. Jamais de texte, de longueur, de nom de fichier ni de chemin.
Le serveur y écrit aussi `object_kept` (objet d'un DOCX conservé, D-084 : `object`, son type, et `detections`, booléen) et `image_confirmation` à la finalisation d'une image confirmée sans texte lisible (D-073), avec l'identifiant du
travail en `request_id` (lien avec `audit.log`) et le canal ; ce type n'est jamais accepté d'un client. Rotation chaque nuit ;
fichiers plus anciens que `SECURITY_EVENTS_RETENTION_DAYS` supprimés (**30 par défaut, à fixer par la DPO**, avec l'accès au journal et
l'information des agents : `docs/note-agents-evenements.md`). Routeur Traefik `app-events` : 30 requêtes par minute et par
utilisateur (rafale 20), corps de 1 Kio.

## 3. Erreurs

Même format que les erreurs existantes de l'application (champ `detail`), plus l'identifiant de corrélation :

```json
{"detail": "Le texte dépasse la taille maximale autorisée (20000 caractères).", "request_id": "8f0d6c3e1b2a4f5e9d7c6b5a4f3e2d1c"}
```

- `detail` est traduit (`app/i18n/`, langue `UI_LANG`) et **générique** : jamais d'écho du texte soumis, de trace, de chemin ni de valeur de champ.
  Le message de validation par défaut de FastAPI, qui recopie la valeur fautive, n'est pas utilisé (D-009).
- `request_id` (32 caractères hexadécimaux) figure aussi dans l'en-tête `X-Request-ID` de **toutes** les réponses des routes v1, succès compris.
  Il est repris dans les journaux de l'application et le journal d'audit pour retrouver une requête.

| Code | Cas |
|---|---|
| 400 | Corps non UTF-8, JSON invalide (y compris surrogate isolée dans une séquence `\u`) |
| 401 | Secret de passerelle absent ou faux (requête qui contourne Traefik) — réponse existante de l'application, sans `request_id` |
| 401 | **Non authentifié** (pas de session, session expirée) : réponse d'oauth2-proxy relayée telle quelle par Traefik, `Content-Type: text/plain`, corps `Unauthorized`, **sans redirection ni JSON ni `request_id`** (D-020). Le client se fie au **code HTTP seul** ; conduite attendue au §8 |
| 401 | **Jeton porteur exigé** (phase « option 2 », D-057, seulement si `EXTENSION_REQUIRE_BEARER=true`, ou toujours pour une origine `moz-extension://`, D-074) : requête sans `Authorization: Bearer <jeton>` (donc authentifiée par le cookie de session), ou avec plusieurs en-têtes `Authorization`. Contrôlé après l'identité, avant l'origine et toute lecture du corps, sur les trois routes ; **JSON avec `request_id`** (ce qui le distingue du 401 d'oauth2-proxy) ; ligne d'audit `bearer_required`. Conduite attendue : se connecter depuis l'extension (option 2), puis renvoyer une fois |
| 403 | **Identité absente** (phase 2 bis, D-035 ; depuis D-057, `X-Auth-Request-User` seul, le courriel n'est plus exigé) : en-tête `X-Auth-Request-User` absent, vide, ou fait uniquement de caractères de contrôle, de format ou d'espaces. Refus avant toute lecture du corps, sur les trois routes (`/version` comprise) ; JSON avec `request_id` ; ligne d'audit `forbidden` (analyse et pseudonymisation). Ne se produit pas pour un utilisateur connecté normalement : oauth2-proxy renseigne toujours ces en-têtes. Conduite attendue : ne pas réessayer ; proposer de se reconnecter, puis de contacter l'administrateur avec le `request_id` |
| 403 | **Origine refusée** (phase 3, D-054, §8.1) : `POST` sans en-tête `Origin`, ou avec une origine absente de `EXTENSION_ALLOWED_ORIGINS` ; `GET /version` avec une origine présente non autorisée ; plusieurs en-têtes `Origin`. Contrôlé après l'identité, avant toute lecture du corps ; JSON avec `request_id` ; ligne d'audit `origin_refused` (analyse et pseudonymisation). Conduite attendue : ne pas réessayer ; contacter l'administrateur avec le `request_id` (identifiant de l'extension à autoriser) |
| 403 | **Client du jeton refusé** (EXT-80, D-077) : la requête porte un jeton porteur (vérifié par oauth2-proxy : signature, émetteur, audience, expiration) obtenu par un client absent d'`EXTENSION_ALLOWED_AZP` : réclamation `azp` (Keycloak, Entra ID v2.0), ou `appid` (Entra ID v1.0), absente, illisible, ou les deux présentes et différentes. Contrôlé après le jeton, avant l'origine et toute lecture du corps ; aussi sur `GET /version` et l'API documents ; JSON avec `request_id` ; ligne d'audit `client_refused`. Conduite attendue : ne pas réessayer ; contacter l'administrateur (client de l'extension à autoriser) |
| 404 | `ENABLE_EXTENSION_API=false` (réponse FastAPI standard `{"detail":"Not Found"}`, identique à aujourd'hui) |
| 413 | Corps au-delà du plafond (en bordure par Traefik, sinon par l'application), ou `text` au-delà de `MAX_TEXT_CHARS` |
| 415 | `Content-Type` autre que `application/json` (protège aussi contre les envois de formulaire intersites, §6) |
| 422 | Corps valide mais non conforme : champ manquant, type faux, champ inconnu, texte vide, thème inconnu ou mal formé |
| 429 | File d'attente des analyses de texte pleine (application, en-tête `Retry-After`), ou limitation de débit Traefik (réponse texte de Traefik, en-têtes `Retry-After` et `X-Retry-In`, **sans** corps JSON ni `request_id`) |
| 503 | `presidio-analyzer` injoignable, en erreur, ou délai `MAX_TEXT_ANALYSIS_SECONDS` dépassé (attente comprise) ; alerte de supervision envoyée |
| 500 | Erreur inattendue : message générique, détail dans les journaux sous le même `request_id` |

Note : le flux documents répond 502 quand Presidio est indisponible. Les routes v1 répondent **503**, plus juste et plus simple à traiter
pour un client qui réessaie (D-005).

### 3.1 Conduite attendue du client, par code (relecture de la phase 2 bis)

Formats **mesurés** à travers la pile le 2026-10-05 (Traefik 3.7.13, oauth2-proxy 7.15.5). Seules les réponses de l'**application** portent
du JSON avec `request_id` ; celles de Traefik et d'oauth2-proxy n'en ont pas : le client se fie au **code HTTP**, jamais au corps.

| Code | Émetteur | Corps | Conduite du client |
|---|---|---|---|
| 200 | application | JSON (§2) | — |
| 400, 415, 422 | application | JSON `detail` + `request_id` | Erreur du client lui-même : ne pas réessayer ; journaliser le `request_id` (jamais le texte) |
| 401 | oauth2-proxy | `Unauthorized` (texte brut) | Session absente ou expirée : ne pas réessayer en boucle, proposer d'ouvrir la page de connexion (§8), puis renvoyer une fois |
| 401 | application | JSON `detail` + `request_id` | Jeton porteur exigé (`EXTENSION_REQUIRE_BEARER=true`, D-057) : se connecter depuis l'extension, puis renvoyer une fois |
| 403 | oauth2-proxy | `Forbidden` (texte brut) | Jeton invalide, expiré ou d'une autre audience (option 2, `bearer_token_login_fallback=false`) : un renouvellement du jeton, puis une nouvelle connexion |
| 403 | application | JSON `detail` + `request_id` | Identité absente (D-035) ou origine refusée (D-054) : ne pas réessayer ; proposer de se reconnecter, puis de contacter l'administrateur avec le `request_id`. Les deux cas ne se distinguent que par le message (`detail`, traduit) : le client n'a pas à les distinguer |
| 404 | application | JSON `{"detail":"Not Found"}`, sans `request_id` | API désactivée (`ENABLE_EXTENSION_API=false`) ou chemin inconnu : informer l'utilisateur que le serveur n'offre pas l'API |
| 405 | application | JSON `{"detail":"Method Not Allowed"}`, sans `request_id` | Bogue du client (mauvaise méthode) |
| 413 | Traefik **ou** application | Traefik : `Request Entity Too Large` (texte brut, sans `Content-Type`) ; application : JSON + `request_id` | Texte trop long : le client vérifie lui-même `max_text_chars` (points de code, `GET /version`) avant l'envoi ; ne pas réessayer tel quel |
| 429 | application **ou** Traefik | Application : JSON + `request_id`, `Retry-After: 1` (file pleine) ; Traefik : texte brut, `Retry-After` et `X-Retry-In` (débit par utilisateur, §7) | Réessayer **une** fois après `Retry-After` secondes, puis abandonner en informant l'utilisateur |
| 500 | application | JSON `detail` + `request_id` | Ne pas réessayer automatiquement ; afficher le `request_id` pour l'administrateur |
| 502, 504 | Traefik | texte brut | Application injoignable ou arrêtée : réessayer plus tard, sans boucle |
| 503 | application | JSON + `request_id` ; `Retry-After: 1` (délai dépassé, `outcome` `timeout`) ou `Retry-After: 5` (analyseur injoignable) | Réessayer **une** fois après `Retry-After`, puis informer l'utilisateur |

Dans **tous** les cas d'échec, le texte n'a pas été pseudonymisé : l'extension ne doit **jamais** envoyer le texte d'origine au service d'IA
par repli silencieux (doctrine : un faux négatif est plus grave qu'un faux positif).

Ce qu'un client ne peut pas apprendre de l'API et doit tenir de sa configuration : l'URL du serveur, l'autorisation de son identifiant (§8.1), l'URL de connexion (§8), les limites de
débit de Traefik (§7, non exposées par `/version`).

## 4. Plafonds et variables d'environnement

Toutes déclarées dans `docker-compose.yml` et dans `env.fr.example` / `env.en.example`.

| Variable | Défaut | Justification |
|---|---|---|
| `ENABLE_EXTENSION_API` | `false` | Fonction nouvelle désactivée par défaut (`CLAUDE.md` §3). |
| `ENABLE_DOCUMENTS_API` | `false` | Routes `/api/v1/documents` de l'onglet Documents (§2.4, D-068). Exige `ENABLE_EXTENSION_API` et `ENABLE_EXTENSION_OIDC` (sinon échec du démarrage). Jeton toujours exigé sur ces routes. Corps de finalisation plafonné à 128 Kio (`MAX_JSON_BODY_BYTES`, égal au label Traefik `docs-bodylimit`). |
| `ENABLE_MANUAL_TERMS`, `MAX_MANUAL_TERMS`, `MAX_TERM_CHARS`, `MAX_TERM_OCCURRENCES_SHOWN` | `false`, `50`, `200`, `2000` | Recherche d'un texte ajouté par l'agent dans un DOCX ou un CSV (§2.4 `…/terms`, D-092) : drapeau (aussi la route web `/api/terms/{job_id}`, routeur Traefik `app-terms`, corps de 8 Kio au plus) ; textes par document ; longueur d'un texte ; occurrences surlignées une à une (au-delà, masquées aussi et comptées, jamais refusées ; coût mesuré : `benchmarks/documents/manual_terms_cost.py`). |
| `MAX_TEXT_CHARS` | `20000` | Mesuré le 2026-10-02 sur la VM (analyseur seul, sans thème, médiane de 5 appels) : 0,29 s à 10 000 caractères, **0,71 s à 20 000**, 2,7 s à 50 000 (croissance plus que linéaire). L'analyseur n'a qu'**un seul worker** partagé avec le flux documents : 20 000 caractères bornent à moins d'une seconde l'attente qu'une requête texte impose à un lot de document. Un prompt courant fait moins de 5 000 caractères. |
| `MAX_TEXT_ANALYSIS_SECONDS` | `10` | Délai total d'une requête (attente dans la file comprise), et délai passé à l'appel HTTP vers Presidio. Environ 14 fois le temps mesuré au plafond de taille : couvre l'attente derrière un lot de document (8 000 caractères au plus, environ 0,25 s) sans laisser un client interactif suspendu. |
| `MAX_TEXT_CONCURRENCY` | `1` | Nombre d'analyses de texte **en cours** à la fois. L'analyseur traite les requêtes une par une ; plus d'une analyse de texte en vol n'accélère rien et allonge l'attente des lots de documents. Avec 1, un lot de document attend au plus une analyse de texte (moins de 1 s au plafond). |
| `ENABLE_EXTENSION_OIDC`, `EXTENSION_OIDC_ISSUER`, `EXTENSION_OIDC_AUDIENCE` | `false`, vide, vide | Jeton OIDC propre à l'extension, vérifié par oauth2-proxy (émetteur, signature, audience exacte, expiration) : [`extension-oidc.md`](./extension-oidc.md) (D-057). |
| `EXTENSION_REQUIRE_BEARER` | `false` | `true` (production) : toute requête sans jeton porteur est refusée (401 `bearer_required`), le cookie de session n'ouvre plus l'API. Exige `ENABLE_EXTENSION_OIDC=true` (sinon échec du démarrage). |
| `EXTENSION_ALLOWED_ORIGINS` | vide | Origines `chrome-extension://<identifiant de 32 lettres a-p>` ou `moz-extension://<UUID fixé par la stratégie, en minuscules>` autorisées sur `/api/v1/`, séparées par des virgules (phase 3, D-054 ; Firefox, D-074 ; §8.1). Vide : toute analyse refusée (403). Entrée mal formée, ou origine `moz-extension://` sans `ENABLE_EXTENSION_OIDC=true` : échec du démarrage. |
| `EXTENSION_ALLOWED_AZP` | vide | Clients autorisés à obtenir le jeton de l'extension (`azp`, ou `appid` d'un jeton Entra ID v1.0), séparés par des virgules (EXT-80, D-077). Contrôlé dès qu'une requête porte un jeton et qu'`ENABLE_EXTENSION_OIDC=true`. Vide avec un jeton exigé (`EXTENSION_REQUIRE_BEARER=true` ou origine Firefox listée) : démarrage refusé ; vide sinon : toute requête avec un jeton est refusée (403, avertissement au démarrage). Entrée mal formée : démarrage refusé |
| `MAX_TEXT_QUEUE` | `8` | Requêtes de texte autorisées à **attendre** leur tour. Au-delà : 429 immédiat. Borne la mémoire retenue par les requêtes en attente (au plus 8 corps de 244 Kio). |

Plafond de corps, **dérivé** et non réglable séparément (D-006) :

```
MAX_TEXT_BODY_BYTES = 12 × MAX_TEXT_CHARS + 4096 = 244096 octets (238 Kio) par défaut
```

- **12 octets par point de code** couvrent le pire cas d'encodage JSON : un caractère hors plan de base échappé en deux séquences `\uXXXX`
  (12 octets), comme le produit un client qui échappe tout l'hors-ASCII (`json.dumps` de Python par défaut). Un caractère UTF-8 brut fait au plus 4 octets.
- **4 096 octets** pour l'enveloppe JSON (`{"text":…,"theme":…}`, espaces, nom de thème de 64 caractères au plus).
- Le plafond est appliqué **dans l'application** (lecture du flux interrompue au-delà, sans tout lire) **et en bordure** par Traefik
  (`maxRequestBodyBytes=244096` sur le routeur dédié). **Les deux valeurs doivent rester égales** ; si `MAX_TEXT_CHARS` change, le label Traefik
  doit être recalculé (commentaire en place à côté du label, comme pour `MAX_UPLOAD_MB`).
- Le plafond global existant (`MAX_REQUEST_BODY_BYTES`, 27 Mio) reste en place, mais il est bien plus large ; le plafond propre aux routes v1
  est vérifié dans leur propre code (D-006).

## 5. Journalisation et audit

- **Journal d'audit séparé** : `/data/audit/audit-extension.log` (même répertoire, même format JSON par ligne, même rotation 10 Mio × 10, rotation
  indépendante). Les événements de prompts, potentiellement très fréquents, ne peuvent ainsi pas évincer l'historique des documents de `audit.log`
  (D-007). `GET /api/audit` continue de lire `audit.log` seul.
- Une ligne par requête aboutie ou rejetée par l'application :

  ```json
  {"timestamp": "2026-10-02T10:00:00+0000", "event": "text_pseudonymize", "request_id": "…", "user": "0a0a0a0a-1111-4111-8111-aaaaaaaaaaaa",
   "theme": "aucun", "text_chars": 61, "entities_found": {"PERSON": 2, "PHONE_NUMBER": 1}, "total_entities": 3,
   "duration_ms": 42, "outcome": "ok"}
  ```

  `user` est le `sub` du fournisseur d'identité (`X-Auth-Request-User`, D-057 point 9) : audit pseudonymisé, voir
  [`audit-identite.md`](./audit-identite.md).
  `outcome` : `ok`, ou une catégorie fermée (`forbidden`, `bearer_required`, `origin_refused`, `client_refused`, `too_large`, `invalid`, `busy`, `analyzer_unavailable`, `timeout`, `error`).
- **Jamais** de texte, de valeur détectée, de marqueur ni de `mapping` : uniquement des métadonnées (utilisateur, types et nombres, longueur, durée,
  identifiant). Un test le démontrera sur le journal d'audit **et** sur les journaux des conteneurs (`app`, `presidio-analyzer`, Traefik).
- Journaux applicatifs : une ligne par requête (`request_id`, route, code, durée, nombre d'entités).
- Métriques Prometheus : compteur de requêtes par route et par issue, histogramme de durée (catégories fermées, aucune donnée utilisateur).

## 6. Modèle de menace (résumé)

| Menace | Contre-mesure |
|---|---|
| Accès non authentifié | Chaîne `oidc-auth` existante. Contournement de Traefik depuis un conteneur voisin : secret de passerelle (401). |
| Usurpation d'identité par en-tête | `forwardAuth` supprime puis repose `X-Auth-Request-*` à partir de la réponse d'oauth2-proxy (vérifié dans le code de Traefik 3.7, `pkg/middlewares/auth/forward.go`). |
| Requête intersites (CSRF) avec le cookie de session | `Content-Type: application/json` exigé (415 sinon) : un formulaire intersites ne peut pas l'envoyer, et un `fetch` intersites avec ce type déclenche un prévol CORS que le serveur refuse (aucun en-tête CORS, aucune origine autorisée). Cookie `SameSite=Lax` en plus. |
| Autre extension du navigateur qui utilise le cookie de session (option 3, phase 3) | Une extension qui a la permission d'hôte sur le serveur obtient le cookie avec ses requêtes (`Sec-Fetch-Site: none`, observé) : liste blanche `EXTENSION_ALLOWED_ORIGINS`, `Origin` exigée sur les `POST` (§8.1). Une extension ne peut pas forger l'en-tête `Origin` avec `fetch` (en-tête interdit) ; un contournement par d'autres API du navigateur est à tester au pentest. |
| Entrée géante | Plafond de corps en bordure et dans l'application (lecture interrompue), `MAX_TEXT_CHARS`, délai maximal. |
| JSON piégé (imbrication profonde, doublons) | Parseur JSON de Pydantic, borné par le plafond de corps ; schéma strict, champs inconnus refusés. |
| Unicode piégeux (surrogates isolées, largeur nulle, NFD, espaces insécables, contrôle bidirectionnel) | Surrogates isolées rejetées. Les autres sont acceptées, puis normalisées avant détection avec une table de correspondance (D-014, phase 2) : positions et pseudonymisation portent sur le texte reçu, invisibles intérieurs compris. Le texte n'est jamais écrit dans un journal, donc pas de risque d'usurpation visuelle des journaux. |
| Déni de service, famine du flux documents | Limitation de débit par utilisateur en bordure ; file bornée et une seule analyse de texte à la fois dans l'application ; délai maximal. Le traitement des documents ne bloque plus la boucle d'événements depuis la phase 2 (EXT-07, D-019 : fil dédié). |
| Identité vide ou absente | 403 avant toute lecture du corps (D-035, phase 2 bis) : aucune requête n'est servie ni auditée sous une identité vide ou commune. Un jeton porteur sans `sub` passe oauth2-proxy sans en-tête d'identité (observé) : refusé ici. |
| Jeton d'une autre application du même émetteur, jeton expiré, mal signé, d'un autre émetteur (option 2) | Vérifiés par oauth2-proxy, audience exacte (`EXTENSION_OIDC_AUDIENCE`), 403 sans repli sur le cookie ; prouvé de bout en bout avec de vrais jetons (D-057, [`extension-oidc.md`](./extension-oidc.md) §3). |
| Jeton de l'extension volé, utilisé sur l'interface web | `Authorization` retiré avant `oidc-auth` sur les routeurs web : le jeton n'ouvre que `/api/v1/`. Durée de vie de 5 min, aucun jeton de rafraîchissement, jamais journalisé (vérifié). |
| Affaiblissement de la détection par le client | Aucun paramètre de seuil, d'entités ni de reconnaisseur ; champs inconnus refusés (422) ; thème inconnu refusé. |
| Énumération (thèmes, utilisateurs) | Les thèmes sont publics pour un utilisateur authentifié (`/version`). Aucune donnée d'autres utilisateurs n'est accessible : pas d'état, pas d'identifiant de tâche. |
| Fuite par les journaux ou l'audit | Métadonnées seulement, démontré par test (§5). `Cache-Control: no-store` sur toutes les réponses (en-têtes de sécurité existants). |
| Fuite par la réponse | La réponse de `pseudonymize` contient les originaux par nécessité : elle ne transite que vers l'utilisateur authentifié qui a envoyé le texte, sur TLS. Rien n'est conservé côté serveur. |
| Marqueur forgé dans le texte d'entrée | Règle de non-collision (§2.3, règle 5) : un marqueur présent dans l'entrée n'est jamais réutilisé, la restauration reste non ambiguë. |

Tests à différer au pentest externe : contournement de la limitation de débit (rotation de sessions, alias d'en-têtes `X_Auth_Request_User`),
injection d'en-têtes à travers la chaîne Traefik → oauth2-proxy, comportement sous charge réelle multi-utilisateurs, robustesse du parseur JSON
face à des corpus de fuzzing, attaques temporelles sur le secret de passerelle depuis le réseau interne.

## 7. Routeur Traefik dédié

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

- **Débit** : 60 requêtes par minute et par utilisateur, rafale de 20. Un prompt envoyé coûte une ou deux requêtes (`analyze` puis `pseudonymize`,
  ou `pseudonymize` seul) ; un usage interactif soutenu dépasse rarement un envoi toutes les 2 secondes. C'est plus que les dépôts de fichiers
  (5/min) et moins que les aperçus (120/min). Valeurs de départ, à revoir après le banc de latence (étape E).
- **Clé par utilisateur plutôt que par IP** (D-008) : la clé par IP pénalise tous les utilisateurs derrière un même NAT ou proxy d'entreprise.
  Vérifié dans la documentation et le code de Traefik 3.7 :
  - `sourceCriterion.requestHeaderName` regroupe les requêtes par valeur d'en-tête (exclusif de `ipStrategy`) ;
  - `forwardAuth` pose les `authResponseHeaders` sur la requête transmise, **après suppression** de toute valeur fournie par le client. Les middlewares
    suivants de la chaîne voient donc l'identité authentifiée : `text-ratelimit` doit être placé **après** `oidc-auth` ;
  - si l'en-tête est absent, la valeur extraite est une chaîne vide : toutes ces requêtes partagent un même seau (pas d'erreur côté Traefik) ;
    depuis la phase 2 bis, l'application les refuse ensuite en 403 (D-035).
    `X-Auth-Request-User` est retenu plutôt que `X-Auth-Request-Email` parce qu'oauth2-proxy le renseigne à partir de l'identifiant de l'utilisateur, alors que l'adresse électronique
    peut manquer dans le jeton. Vérifié le 2026-10-12 (D-057) : c'est le `sub`, pour une session comme pour un jeton porteur, et cookie et
    jeton d'un même agent partagent un seau (`e2e_extension_oidc.py ratelimit`).
  - Vérifié de bout en bout en phase 2 (`benchmarks/results/multi-user-20261005T061725.md` : deux comptes, même IP, seaux distincts).
- **Plafond de corps** : `buffering` met tout le corps en mémoire jusqu'à `memRequestBodyBytes` ; au plafond de 238 Kio, le tampon disque n'est jamais utilisé.

**Documents (D-068)** : deux routeurs de plus, au-dessus d'`app-text` et sans `strip-authorization` (le jeton est l'authentification) :
`app-docs-upload` (`POST /api/v1/documents` seulement : `upload-bodylimit`, égal à `MAX_REQUEST_BODY_BYTES`, et 5 dépôts par minute et
par utilisateur, rafale de 10, comme l'interface web) et `app-docs` (le reste de `/api/v1/documents/` : 120 requêtes par minute et par
utilisateur, rafale de 150, comme les aperçus, et corps de 128 Kio, égal à `MAX_JSON_BODY_BYTES`). Test d'alignement :
`app/tests/test_documents_api.py`.

## 8. Authentification de l'extension

**Phase 2 (D-010, option 1 ; D-020)** : le routeur `/api/v1/` n'utilise plus `oauth2-errors`. Une requête non authentifiée reçoit le **401**
d'oauth2-proxy, relayé tel quel : corps `Unauthorized` en texte brut, sans redirection. Le corps n'est **pas** du JSON : seul le code compte.
`oidc-auth` et le secret de passerelle restent exigés ; les autres routes (interface web) gardent la redirection vers la connexion.

Ce que doit faire le client sur un 401 : ne pas réessayer en boucle ; proposer à l'utilisateur d'**ouvrir la page de connexion** d'Obfusk8
dans un onglet (`https://<domaine>/oauth2/start?rd=%2F`), puis renvoyer la requête une fois la session ouverte. Aucun texte n'a été
analysé ni conservé côté serveur.

**Phase 3 (D-054)** : le **prototype** utilise l'**option 3** de D-010 : le cookie de session d'oauth2-proxy (`_oauth2_proxy`, `Secure`,
`HttpOnly`, `SameSite=Lax`) accompagne les requêtes de l'extension grâce à sa permission d'hôte. Observé le 2026-10-07 (Chromium,
panneau latéral) : cookie envoyé avec `fetch(…, {credentials: "include"})`, `Sec-Fetch-Site: none`, aucune réponse CORS nécessaire ;
réglages du cookie inchangés. Le client se connecte en ouvrant `/oauth2/start?rd=%2F` dans un onglet ; la session dure `cookie_expire`
(1 h), puis 401. L'**option 2** (jeton OIDC propre à l'extension) est **obligatoire pour la production** (D-045 §C point 18). L'option 4 (jetons d'API
propres à Obfusk8) reste écartée.

**Phase « option 2 » (D-057)** : l'extension envoie son propre jeton d'accès (`Authorization: Bearer`, sans cookie), vérifié par
oauth2-proxy (`ENABLE_EXTENSION_OIDC=true`) ; un jeton invalide reçoit **403** en texte brut (pas de repli sur le cookie) ; avec
`EXTENSION_REQUIRE_BEARER=true` (production), une requête sans jeton reçoit **401 JSON** `bearer_required`. Détail, preuves et
configuration du fournisseur : [`extension-oidc.md`](./extension-oidc.md).

### 8.1 Origine de l'extension (phase 3, D-054 point 6)

Avec le cookie de session, **toute** extension du navigateur qui a une permission d'hôte sur le serveur pourrait appeler l'API au nom de
l'utilisateur. Le serveur n'accepte donc que les origines listées dans `EXTENSION_ALLOWED_ORIGINS` :

| Requête | `Origin` absente | `Origin` présente, non autorisée | `Origin` autorisée |
|---|---|---|---|
| `POST /api/v1/text/analyze`, `/pseudonymize` | 403 | 403 | traitée |
| `GET /api/v1/version` | traitée | 403 | traitée |

- Ce que le client envoie : rien de plus ; Chrome pose lui-même `Origin: chrome-extension://<identifiant>` sur un `POST` depuis une page
  d'extension, et n'en pose pas sur un `GET` (observé). Un client hors navigateur (bancs) envoie l'`Origin` de l'extension du laboratoire.
- Comparaison exacte (minuscules, sans barre finale) ; plusieurs en-têtes `Origin` : refus. L'origine de l'interface web
  (`https://<domaine>`) est refusée : l'interface n'appelle pas l'API.
- Contrôle après l'identité (D-035), avant toute lecture du corps ; refus en 403, JSON avec `request_id`, audit `origin_refused`.
- Ce n'est **pas** une authentification (un client hors navigateur forge `Origin`) : la règle protège la session d'un utilisateur contre
  les autres extensions de **son** navigateur. Réexaminée pour les jetons (D-057) : **conservée** telle quelle, défense en profondeur sans coût
  ([`extension-oidc.md`](./extension-oidc.md) §5).
- **Firefox** (phase « Firefox », D-074) : Firefox envoie `Origin: moz-extension://<UUID>`, un UUID tiré au hasard à chaque installation,
  **sauf** si la stratégie d'entreprise le fixe (préférence `extensions.webextensions.uuids`, avec
  `extensions.webextensions.keepUuidOnUninstall`). Observé sur Firefox ESR 153 et 162 (2026-12-20) : avec la permission d'hôte, `POST` avec
  `Origin: moz-extension://<UUID fixé>`, `GET` sans `Origin`, comme Chrome. Règle :
  - l'UUID **fixé** se liste exactement comme un identifiant Chrome (`moz-extension://` suivi de l'UUID en minuscules, sans accolades ni
    barre finale) ; un autre UUID (autre installation, UUID modifié dans `about:config`) est refusé (403) ;
  - une requête dont l'`Origin` est `moz-extension://…` doit porter un jeton (`Authorization: Bearer`), **quelle que soit** la valeur
    d'`EXTENSION_REQUIRE_BEARER` : sinon 401 `bearer_required` (les constructions Firefox sont en OIDC seulement) ;
  - le serveur refuse de démarrer si une origine `moz-extension://` est listée sans `ENABLE_EXTENSION_OIDC=true` (sans vérification des
    jetons par oauth2-proxy, un en-tête `Bearer` forgé accompagné du cookie passerait) ;
  - règle Chrome inchangée.

## 9. Décisions ouvertes

- Source de `presidio_version` (D-013) : toujours `null`, l'API REST de Presidio n'exposant pas sa version ; les versions **déclarées** de
  l'analyseur entrent dans `detection_config` (phase 2 bis).
- Type retenu lors d'un chevauchement (D-031) : au backlog de détection (`docs/BACKLOG-detection.md`), règle actuelle inchangée (§2.3).
- Authentification de l'extension : option 3 pour le prototype (phase 3, D-054) ; **option 2 obligatoire avant la production** (§8),
  faite côté serveur et testée au laboratoire (D-057) ; reste la configuration chez le fournisseur de l'établissement (EXT-68).
