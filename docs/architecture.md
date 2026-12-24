# Architecture d'obfusk8

Document de synthèse, à jour au 2026-12-22, pour qui découvre le projet : DSI, RSSI, DPO, pentesteur, futur mainteneur. Il décrit ce
qui est **en service** ; l'histoire du projet est dans [`historique.md`](historique.md), les raisons de chaque choix dans
[`DECISIONS.md`](DECISIONS.md), les limites connues dans [`FINDINGS.md`](FINDINGS.md). L'extension de navigateur a son propre document
d'architecture (dépôt `obfusk8-extension`, `docs/architecture.md`).

## 1. Objet et principes

obfusk8 est un outil **auto-hébergé** de pseudonymisation et de caviardage : des documents (PDF, DOCX, CSV, images PNG et JPEG) dans une
interface web, et des prompts destinés à un service d'IA, par une extension de navigateur. Cible : données sensibles, notamment
médicales. Quatre principes gouvernent toute la conception :

1. **Un faux négatif est plus grave qu'un faux positif.** Un faux positif se corrige en un clic pendant la révision ; un faux négatif fuit
   en silence. D'où la **révision humaine obligatoire** avant toute finalisation.
2. **Les scores de détection ne sont pas calibrés** (score fixe de 0,85 pour le NER de Presidio) : aucun client ne règle un seuil ni ne
   filtre sur le score ; seuils et reconnaisseurs sont portés par le serveur et ses thèmes (D-003).
3. **Aucune donnée réelle** dans le dépôt, les tests, les corpus ou les journaux.
4. **Hors ligne** : l'application n'a aucun accès à Internet (réseaux Docker `internal: true`).

## 2. Composants

```
 Navigateur (interface web)        Extension (Chrome, Edge, Firefox)
            │  HTTPS 443 (BIND_ADDRESS seulement)   │  jeton OIDC (ou cookie au laboratoire)
            ▼                                       ▼
 ┌──────────────────────── Traefik v3 ────────────────────────┐   ← TLS, un routeur par famille de routes :
 │ routeurs, limitation de débit, plafonds de corps,          │     limitation de débit, plafond de corps,
 │ secret de passerelle, retrait de l'en-tête Authorization   │     secret de passerelle injecté
 └───────────────┬────────────────────────────────────────────┘
                 │ forwardAuth                      ┌──────────────────────────────┐
                 ├────────────► oauth2-proxy ◄─────►│ Fournisseur d'identité OIDC  │
                 │   (session, jeton porteur,       │ établissement (Entra ID…)    │
                 │    en-têtes X-Auth-Request-*)    │ Keycloak : laboratoire seul  │
                 ▼                                  └──────────────────────────────┘
        app (FastAPI, 1 worker, seccomp bloquant)
          │  HTTP, réseau interne « backend »
          ▼
        presidio-analyzer (construit sur notre base)        ICAP (antivirus, facultatif) · syslog (alertes)
```

| Composant | Rôle | Ressources, réseau |
|---|---|---|
| **Traefik** | Seul point d'entrée : TLS, routage par labels, limitation de débit, plafonds de corps, secret de passerelle (`gateway-secret@file`), middleware `strip-authorization` sur les routes web | Ports 80 et 443 publiés sur la seule adresse `BIND_ADDRESS` (D-047) ; adresse fixe `10.89.18.10` sur `app-internal`, seule source de confiance des en-têtes de transfert |
| **docker-socket-proxy** | Accès en lecture seule de Traefik à l'API Docker | Réseau dédié |
| **oauth2-proxy** | Authentification OIDC (forward auth) : session par cookie pour l'interface web, jeton porteur à audience exacte pour l'extension (D-057) ; transmet `X-Auth-Request-User` (`sub`), `-Email`, `-Groups` | PKCE S256 (EXT-49) ; journal sans courriel (EXT-67) |
| **app** | Application FastAPI : interface web, flux documents, API texte et API documents de l'extension, journal d'audit | 1 CPU, 1 Go, 256 processus, **un seul worker** ; `read_only`, `cap_drop: ALL`, `no-new-privileges`, profil seccomp bloquant `seccomp/app-enforce.json` |
| **presidio-analyzer** | Détection (NER spaCy et reconnaisseurs) | 1,5 CPU, 2 Go ; réseau `backend` interne ; image construite depuis la roue PyPI de Presidio (D-052) |
| **Keycloak** | Fournisseur d'identité du **laboratoire seulement** (profil Compose `lab`, D-046) | Servi en HTTPS par Traefik (`keycloak.lab.local`), console restreinte par `KEYCLOAK_ADMIN_ALLOWED_IPS` |

Modules de `app/` : `main.py` (interface web, flux documents), `text_api.py` et `text_api_models.py` (API texte), `documents_api.py`
(API documents de l'extension), `document_worker.py` (processus fils par document), `pdf_pages.py` et `page_reading.py` (OCR),
`hidden_content.py` et `docx_objects.py` (contenu caché des fichiers finaux), `name_hints.py` (indices de noms), `text_normalization.py`,
`events_api.py` (événements de sécurité de l'extension), `audit_access.py`, `antivirus.py` (ICAP), `supervision.py` (alertes),
`metrics.py`, `branding.py`.

## 3. Flux

### 3.1 Documents dans l'interface web

1. **Dépôt** (`/api/detect`) : contrôle d'origine (`Origin`, à défaut `Referer`, égal à `https://${APP_DOMAIN}`), identité obligatoire
   (403 sinon), quota de documents en attente par utilisateur (`MAX_PENDING_JOBS_PER_USER`, 429) et plafond commun (`MAX_PENDING_JOBS`,
   503) (D-048) ; plafond de la mémoire occupée par les documents en attente (`MAX_PENDING_MB`, 503) : chacun compte ce qu'il garde
   dans le processus `app` (fichier, détections, zones, page de révision), une analyse en cours deux fois son fichier ; refus à
   l'entrée seulement, jamais une révision retirée (D-094) ; antivirus ICAP s'il est configuré.
2. **Détection**, dans un **processus fils** par document, tué à l'échéance (`MAX_DETECTION_SECONDS` + marge) ou à l'annulation (D-079).
   Les analyses attendent leur tour sur leurs propres fils, hors du fil documents : `MAX_CONCURRENT_ANALYSES` à la fois, une par agent,
   une place libérée allant à l'agent servi le moins récemment (D-094), sauf si un document attend depuis plus de 30 s : le plus ancien passe alors en premier (EXT-96) ; le fils signale la page en cours, affichée par la page d'attente
   et l'extension (`?progress=1`) (D-093). Le processus `app` n'ouvre plus aucun document avec PyMuPDF : la
   génération (EXT-93) et chaque page d'aperçu (EXT-95, `MAX_CONCURRENT_PREVIEWS` à la fois) ont leur propre processus fils. Un PDF trop long est refusé à l'entrée par coût estimé
   (`MAX_PDF_ANALYSIS_CHARS` 400 000, `PDF_OCR_PAGE_COST_CHARS` 8 000, EXT-75, D-093). Localisation des zones : une page de texte par
   page, une détection par rectangle (copies comptées dans son poids), regroupement par bandes ; banc `pdf_long_bench.py`.
   - Une page sans texte exploitable, ou couverte à 50 % ou plus par des images, est **lue par l'OCR** à 300 dpi et reconstruite en image
     sans couche de texte (D-069). Lecture orientée, redressée et doublée ; une lecture insuffisante (moins de 80 de confiance ou de 80 %
     de mots reconnus) refuse le document en nommant la page (D-071).
   - Les images insérées dans une page texte sont lues dans leur région affichée (D-080).
   - Une image déposée directement est lue de la même façon, orientation EXIF appliquée une fois au dépôt (D-072) ; sans texte lisible,
     elle n'est générée qu'après la confirmation explicite de l'agent (D-073).
3. **Révision humaine** : chaque détection est acceptée, ignorée ou complétée ; aperçus par `/api/preview_image`. Valeur manquée :
   rectangle sur un PDF ou une image ; dans un DOCX ou un CSV, texte sélectionné par l'agent et cherché par le serveur
   (`/api/terms/{job}`, `manual_terms.py`, drapeau `ENABLE_MANUAL_TERMS`, D-092) : texte normalisé, sans casse ni accents, en mots
   entiers ; les occurrences gardées avec le travail sont exactement celles masquées à la finalisation, le client ne renvoie que des
   identifiants ; le terme n'est ni gardé ni journalisé.
4. **Finalisation** (`/api/finalize`, par `fetch` depuis la page de révision : un refus ou une erreur s'affiche au-dessus de la
   révision, laissée telle quelle) : une zone demandée et non applicable bloque la génération, jamais ignorée ; une zone acceptée
   mais non appliquée donne 500 et le travail revient dans la file (D-092, EXT-89) ; caviardage par `app` elle-même (pixels noircis, texte retiré), purge des métadonnées et du
   **contenu caché** par listes blanches (pièces jointes, scripts, propriétés… D-082) ; graphiques et SmartArt des DOCX retirés sauf
   choix de l'agent (D-084) ; une image DOCX affichée nulle part n'est ni proposée ni gardée, son nombre est signalé (EXT-94). La
   génération attend sur un fil de génération (`MAX_CONCURRENT_ANALYSES` à la fois), son travail dans un processus fils tué à
   l'échéance (`MAX_DETECTION_SECONDS`) ; tout échec (refus, échéance, arrêt) rend la révision et ne laisse aucun fichier partiel
   (EXT-93, D-094).
5. **Téléchargement** (`/api/download`) : servi **seulement à l'utilisateur qui a finalisé** (EXT-76) ; tout autre appelant reçoit la
   réponse d'un identifiant inconnu.

### 3.2 API texte de l'extension (`/api/v1/`)

Contrat de référence : [`api-extension.md`](api-extension.md) (FR) et [`api-extension.en.md`](api-extension.en.md) (EN).
`GET /api/v1/version` (version de l'API, empreinte `detection_config`), `POST /api/v1/text/analyze` (positions en points de code et en
UTF-16, sans score), `POST /api/v1/text/pseudonymize` (marqueurs `⟦TYPE_N⟧`). L'extension pseudonymise elle-même à partir de
`analyze`, avec les règles portées ligne à ligne et vérifiées octet pour octet (`benchmarks/conformity/`). Drapeau
`ENABLE_EXTENSION_API`, désactivé par défaut.

Contrôles, dans l'ordre : identité non vide (D-035) ; `Origin` exactement dans `EXTENSION_ALLOWED_ORIGINS` (`chrome-extension://<id>`,
`moz-extension://<UUID fixé>`, D-074) ; client émetteur du jeton dans `EXTENSION_ALLOWED_AZP` (D-077) ; corps lu dans la route, borné
à `12 × MAX_TEXT_CHARS + 4096` octets (D-006), validé strictement, erreurs génériques (D-009). Limitation de débit par utilisateur et
file d'analyse bornée (`text_api.py`). Reconnaisseurs de `app/themes/extension/` (secrets ; tous les flux depuis D-091), indices de
noms (`name_hints.py`, D-064, D-065 ; tous les flux depuis D-091).

### 3.3 API documents de l'extension (`/api/v1/documents`)

`documents_api.py`, drapeau `ENABLE_DOCUMENTS_API` (exige l'API texte et le jeton OIDC), jeton toujours exigé (D-068). Elle appelle les
**mêmes fonctions** que le flux web (détection sans rendu, révision, finalisation) : toute modification du flux documents vaut pour les
deux accès. Résultats dans `WORKDIR/extension/`, hors de portée de `/api/download`, effacés au premier téléchargement. Routeurs
`app-docs-upload` et `app-docs` ; la recherche d'un terme (`…/terms`, D-092) passe par `app-docs`.

### 3.4 Événements de sécurité de l'extension (`/api/v1/events`)

`events_api.py`, drapeau `ENABLE_SECURITY_EVENTS` (D-081) : l'extension signale qu'un agent a passé outre un contrôle, ou qu'un
contrôle est désactivé. Corps strict de trois champs (512 octets au plus), jamais de contenu. Note aux agents :
[`note-agents-evenements.md`](note-agents-evenements.md).

### 3.5 Authentification et identité

- **Interface web** : session oauth2-proxy (cookie). Les routes de documents utilisent `doc-auth-errors` (redirection sur 401 seulement)
  : `oauth2-errors` changerait un 403 de l'application en déconnexion (EXT-57).
- **Extension** : jeton OIDC propre (PKCE S256), accepté par oauth2-proxy (`OAUTH2_PROXY_SKIP_JWT_BEARER_TOKENS`, audience exacte
  `EXTENSION_OIDC_AUDIENCE`) ; `EXTENSION_REQUIRE_BEARER=true` en production (D-057). Le cookie de session n'est admis qu'au laboratoire.
  Guide : [`extension-oidc.md`](extension-oidc.md).
- **Identité** : le `sub` (`X-Auth-Request-User`) dans tous les flux (audit, quotas, propriété des documents, débit) ; le courriel n'est
  pas une identité. Chez Entra ID, une seule inscription d'application pour oauth2-proxy et l'API (EXT-68). Note DPO :
  [`audit-identite.md`](audit-identite.md).
- **Consultation de l'audit** (`/api/audit`) : réservée aux groupes `AUDIT_ADMIN_GROUPS`, fermée par défaut (D-086).

## 4. Détection

Presidio (NER spaCy, langue `fr`) et reconnaisseurs personnalisés envoyés à chaque requête (`ad_hoc_recognizers`) :
`app/themes/common.json` pour tous les flux, un fichier par **thème** (médical, informatique, comptabilité), et les secrets
(`app/themes/extension/secrets.json`) pour tous les flux depuis D-091. **Indices de noms** (`name_hints.py`, D-064, D-065) dans tous les
flux depuis D-091 : noms tapés en minuscules après un indice, mots de fonction. Documents : colonnes de tableau reconnues par leur
en-tête ou leur libellé (secrets compris, un seul en-tête suffit, EXT-40) ; retours à la ligne d'un même bloc PDF joints pour l'analyse
(EXT-41). Seuil `DEFAULT_SCORE_THRESHOLD=0.4` sans thème ; chaque thème a les siens. Point d'entrée unique vers l'analyseur
(`main._analyze_normalized`) : normalisation Unicode (tirets, apostrophes, espaces insécables, largeur nulle, NFD) **avec table de
correspondance des positions** (D-014). Propagation des valeurs exactes à toutes les occurrences (D-012). Chevauchements : zone masquée =
union, type le plus spécifique (D-031). Limites connues et pistes : [`BACKLOG-detection.md`](BACKLOG-detection.md) ; la détection est
améliorée après le pilote (D-083).

## 5. Modèle de menace

- **Biens protégés** : le contenu des documents et des prompts (données de santé, données personnelles), l'identité des agents dans
  les journaux, les secrets de l'installation.
- **Ce dont on se protège** : la fuite par erreur humaine (valeur non masquée, document non caviardé envoyé à une IA) ; le contournement
  trop aisé de l'extension par habitude (D-022) ; un utilisateur authentifié malveillant ou négligent (épuisement, accès aux documents
  d'autrui, énumération) ; un attaquant du réseau local sans compte (aucune route sans authentification ni secret de passerelle) ;
  une entrée piégée (fichier géant, Unicode piégeux, PDF malformé, contenu caché).
- **Hors périmètre** : l'initié déterminé (capture d'écran, téléphone) ; un poste compromis ; le fournisseur d'identité lui-même ;
  la détection des visages et éléments visuels (D-073). Ces limites relèvent des règles d'usage et de la formation (dossier du pilote §6).

## 6. Mesures de sécurité et leur vérification

| Mesure | Mise en œuvre | Vérification | Référence |
|---|---|---|---|
| Aucune route sans authentification | `oidc-auth` sur tous les routeurs ; `_GatewaySecretMiddleware` exige le secret injecté par Traefik | `e2e_auth_errors.py` ; secret de passerelle : `test_main_units.py` | audit 3.7 |
| Un routeur par famille de routes exposées | Labels Traefik de `docker-compose.yml` (`app-upload`, `app-cancel`, `app-terms`, `app-preview`, `app-analysis`, `app-text`, `app-docs-upload`, `app-docs`, `app-audit`, `app-events`, `app-metrics`) ; tout le reste tombe dans `app`, sans limite de débit | Revue de `docker-compose.yml` | `CLAUDE.md` §5 |
| Plafonds en double | Traefik **et** application (`MAX_REQUEST_BODY_BYTES`, plafond des routes v1) | `test_body_limit.py` | D-006 |
| Contrôle d'origine | Flux documents : `https://${APP_DOMAIN}` ; API v1 : liste blanche exacte | `test_document_availability.py`, `test_text_api_origin.py`, `e2e_availability.py` | D-048, D-055, D-074 |
| Jeton de l'extension | Audience exacte, `azp` vérifié, `Authorization` retiré des routes web | `test_text_api_bearer.py`, `e2e_extension_oidc.py` (mode `tokens`, référence d'audience) | D-057, D-076, D-077 |
| Identité = `sub`, documents par propriétaire | `_document_user`, `_request_user`, `_RESULT_OWNERS` | `test_identity_sub.py`, `test_download_owner.py` | D-057, EXT-76 |
| Anti-épuisement | Quotas, file bornée, processus fils tué à l'échéance, coût d'entrée d'un PDF, analyses simultanées bornées (une par agent, équité), mémoire des documents en attente bornée (`MAX_PENDING_MB`), génération dans un processus fils | `test_document_child_process.py`, `test_document_worker.py`, `test_analysis_queue.py`, `test_pending_megabytes.py`, `test_generation_isolated.py`, `e2e_text_api.py`, `e2e_documents_api.py long`, `concurrent`, `memory`, `cap` et `equity`, `pdf_long_bench.py` | D-048, D-079, EXT-75, D-093, D-094 |
| Aucun contenu dans les journaux | Métadonnées seulement (utilisateur, type, nombre, durée, identifiant de corrélation) ; jetons jamais journalisés | `test_audit_log.py`, `check_no_content_in_logs.py`, `check_no_identifier_in_logs.py`, `check_tokens_not_logged.py` | `CLAUDE.md` §5 |
| Pages de révision web (JavaScript) | Génération par `fetch`, révision conservée après une erreur, termes ajoutés, clavier (D-092) | `benchmarks/e2e/web_review_page.sh` (vraies pages, Chromium, serveur simulé) | D-092 |
| Fichier final sans fuite | Pixels noircis, texte retiré, contenu caché et métadonnées purgés | `test_pdf_pages.py`, `test_pdf_photos.py`, `test_hidden_content.py`, `test_docx_objects.py`, `check_final_document.py` (relecture par OCR orienté) | D-069, D-071, D-082 |
| Durcissement des conteneurs | seccomp bloquant (liste blanche par observation), `read_only`, `cap_drop: ALL`, `no-new-privileges`, limites, rotation des journaux | Suite exécutée sous le profil (`app/run-tests.sh`) ; méthode dans [`../seccomp/README.md`](../seccomp/README.md) | D-016 |
| Chaîne d'approvisionnement | Images tierces épinglées par condensat ; paquets verrouillés par empreintes ; `pip` retiré des images ; aucune HIGH ou CRITICAL corrigeable livrée | `tools/dependencies/`, `test_dependency_tools.py`, `test_dependency_advisories.py` ; [`DEPENDENCIES.md`](DEPENDENCIES.md) | D-040, D-065, D-083 |
| Fichiers sans caractère de format caché | Séquences d'échappement seulement | `test_repo_hygiene.py` | EXT-39 |
| Pas de télémétrie | `OTEL_SDK_DISABLED=true`, `telemetry=` de FastAPI coupé | `test_fastapi_corrige_et_telemetrie_coupee` | D-086 |

Ce qui reste à éprouver par un tiers : [`perimetre-pentest.md`](perimetre-pentest.md). Synthèse publique : [`../SECURITE.fr.md`](../SECURITE.fr.md).

## 7. Exploitation

- **Installation** : laboratoire [`../deploiement-lab.md`](../deploiement-lab.md) ; pilote [`deploiement-pilote.md`](deploiement-pilote.md)
  et décisions préalables [`preparation-pilote.md`](preparation-pilote.md). Une seule pile par hôte (journal d'audit et fichiers de
  travail partagés), projet Compose nommé `obfusk8`.
- **Données sur l'hôte** : `/var/lib/anonymiseur/workdir` (fichiers de travail) ; `/var/log/anonymiseur-audit` (`audit.log` pour les
  documents, `audit-extension.log` pour l'API texte, rotation indépendante, D-007).
- **Images** : tierces épinglées par condensat ; `app` et l'analyseur construits localement (`docker compose -f docker-compose.yml -f
  docker-compose.build.yml build`), jamais publiés avant le pentest (D-042) ; Python défini à un seul endroit (`x-python-base`).
  Fichiers de retour arrière `docker-compose.rollback-*.yml`.
- **Maintenance** : [`maintenance-dependances.md`](maintenance-dependances.md) (veille mensuelle, immédiate pour une HIGH ou CRITICAL sur
  un composant exposé) ; état des versions dans [`DEPENDENCIES.md`](DEPENDENCIES.md).
- **Supervision** : métriques (`/metrics`, liste d'adresses autorisées), alertes par syslog (`supervision.py`).
- **Langues** : interface FR et EN (`app/i18n/`, `UI_LANG`) ; ajouter une langue : [`traduire-interface.md`](traduire-interface.md).

## 8. Limites et risques acceptés

Constats ouverts et risques acceptés, avec leur justification : [`FINDINGS.md`](FINDINGS.md). Ceux qui concernent le pilote sont
classés par interlocuteur dans [`preparation-pilote.md`](preparation-pilote.md) §7 et §9.

## 9. Pour aller plus loin

| Besoin | Document |
|---|---|
| Présentation, démarrage | [`../README.md`](../README.md) |
| Contrat de l'API | [`api-extension.md`](api-extension.md) |
| Décisions et leur état | [`DECISIONS.md`](DECISIONS.md) |
| Ce qui a été fait, phase par phase | [`historique.md`](historique.md) |
| Bancs de mesure | [`../benchmarks/README.md`](../benchmarks/README.md) |
| Documents archivés | [`archives/README.md`](archives/README.md) |
