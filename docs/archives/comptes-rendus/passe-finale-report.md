# Compte rendu — passe finale du prototype (2026-12-20)

Branches locales empilées, une par lot (`final/1-auth` depuis `docs/ext80-azp`, puis chaque lot depuis le précédent), dans chaque dépôt
concerné. Rien n'est poussé. Plan validé : D-078.

## Étape A — inventaire (validé le 2026-12-20)

Destinations : un lot de cette passe, « pilote » (D-045, hors de portée : DSI, DPO, RSSI, juridique, postes réels) ou « après le pilote ».

| Point | Destination |
|---|---|
| EXT-80, EXT-66 ; EXT-43 (ajouté par l'humain) | Lot 1 |
| EXT-75 ; EXT-59 (mesure mémoire) ; analyse en arrière-plan ; seuils PDF ; D-045 p.29 | Lot 2 (EXT-59 aussi pilote p.17) |
| Images insérées (détection 11) ; D-045 p.28 | Lot 3 |
| Journal des événements de sécurité (D-045 p.36) ; EXT-E-24 ; EXT-67 (accord D1) | Lot 4 |
| Détection 2, 3, 4, 5, 6, 8, 9, 10 (EXT-18, 32, 41, 42, 40, jeu indépendant, prénom seul, indices dans les documents) ; latence | Lot 5 |
| EXT-01, EXT-72, EXT-73, EXT-71 (accord D2), EXT-64 | Lot 6 |
| EXT-E-27, EXT-E-03, EXT-E-13 ; dossier pilote ; périmètre du pentest ; D-045 p.8 et 12 | Lot 7 |
| EXT-05, 25, 36, 53, 68, 70 ; EXT-E-01, 02, 05, 14, 17, 19, 20, 24, 25, 26 ; D-045 p.4-7, 9-11, 13-17, 20, 22-27, 30-35 | Pilote |
| EXT-06, EXT-19, EXT-69 ; détection 7 et 12 ; ajout d'un terme pendant la révision ; backlog de l'extension (thèmes, extrait reconnu, seuil de collage, lecture sans `blob:`) | Après le pilote |
| EXT-63 | Humain (console Keycloak) |

## Lot 1 — Authentification (`final/1-auth`, serveur)

**Fait** :
- **EXT-80** : l'application lit le client du jeton (`azp`, ou `appid` d'un jeton Entra ID v1.0) dans la charge utile déjà vérifiée par
  oauth2-proxy et le compare à `EXTENSION_ALLOWED_AZP`, sur l'API texte (`/version` compris) et l'API documents : 403
  `client_refused`, audit et métriques. Jeton illisible, sans client, ou à deux clients différents : refusé. Démarrage refusé si la liste
  est vide alors que le jeton est exigé. Tests écrits d'abord (28 en échec, puis verts) ; un test a révélé qu'un `azp` de type liste
  aurait fait tomber la route en 500 (corrigé avant le premier commit).
- **Entra ID** (vérifié à la source) : `azp` en v2.0, `appid` en v1.0 ; version fixée par l'inscription de l'API
  (`requestedAccessTokenVersion`, `2` recommandé) ; compatible avec l'inscription unique (D-045 p.24), où EXT-66 reste entier.
- **Banc `tokens`** : « audiences multiples » et l'audience d'oauth2-proxy obtenue par un autre client passent en **refus** (403 de
  l'application). EXT-66 : couvert en partie.
- **EXT-43** : observé sur oauth2-proxy 7.15.6 : le compte sans courriel vérifié reçoit déjà 403 ; deux chemins répondaient encore 500
  (`/oauth2/callback` sans paramètre ; `state` mal formé). Corrigé : middleware Traefik `auth-errors` (500 → 403, page d'erreur
  d'oauth2-proxy, aucun en-tête transmis) et pied de page qui explique les causes d'un refus (sans version, EXT-44). Test
  `benchmarks/e2e/e2e_auth_errors.py`, en échec avant, vert après.
- **Jeu indépendant** : `tools/holdout/convert.py` et sa notice.
- **Disque** : 26 étiquettes d'images supprimées (liste nominative du compte rendu de l'étape A), 2 Go libérés.

**Modifications sous accord** (D-078) :
- D4, `docker-compose.yml` : variable `EXTENSION_ALLOWED_AZP` de `app` ; étiquettes du middleware `auth-errors` sur le routeur `auth`.
- D1, `oauth2-proxy.cfg` : `footer` (texte d'explication au lieu de `-`).
- Hors dépôt : `.env` du laboratoire, `EXTENSION_ALLOWED_AZP=obfusk8-extension,obfusk8-extension-test` (copie de l'ancien :
  `~/.cache/obfusk8-firefox/env.avant-lot1`) ; image `app` reconstruite (retour arrière : `obfusk8-local:avant-final1-app`) ; `app` et
  `oauth2-proxy` recréés ; clients témoins appliqués au Keycloak du laboratoire.

**Résultats de clôture** (observé, 2026-12-20) :

| Vérification | Résultat |
|---|---|
| Suite serveur (`app/run-tests.sh`, image reconstruite) | 1 026 passés |
| `check` de l'extension | 207/207 |
| Banc `tokens` | 60/60 (dont la référence d'audience, 15 cas) |
| `e2e_auth_errors.py` | 0 échec (13 chemins sans 500, compte sans courriel 403) |
| Corpus principal | masquage 0,983 sous chaque thème (seuil 0,953) |
| Secrets | 21/21, 0 faux positif, tous thèmes |
| Zones des documents | aucune zone perdue (`doc-zones-20261220T203000` contre `doc-zones-20261219T192251`) |
| 8 cas web | 8/8, aucune valeur exposée dans les fichiers finaux |
| `e2e-lab` / `e2e-lab-firefox` | 5 + 1 lent ignoré / 3/3 par version |
| Journaux sans contenu | 0 valeur retrouvée sur 633 |

**Écarts** : `ruff` signale toujours l'`except` d'EXT-64 et l'ordre des importations de `test_documents_api.py` (antérieurs ; lot 6).

## Lot 2 — Documents interruptibles et en arrière-plan (`final/2-documents`, serveur et extension)

**Fait** :
- **Processus fils par document** (`app/document_worker.py`, `forkserver`) : tué à `MAX_DETECTION_SECONDS` + `DETECTION_KILL_MARGIN_SECONDS`
  (90 + 10 s) ou à l'annulation. Observé sur la pile en blocage réel : échéance abaissée à 8 + 1 s, PDF dense de 10 pages, fils tué à
  9,1 s (code -9), message du PDF trop long, aucun fils restant. EXT-75 résolu.
- **Analyse en arrière-plan** (interface web et API) : admission immédiate (taille, identité, quota) ; page d'attente qui se recharge
  (web) ou `POST` 202 puis `GET` d'état (API) ; annulation pendant l'analyse (processus tué, place libérée, audit), effacements de
  l'extension compris ; la page de révision web peut être rechargée.
- **Extension** : état interrogé chaque seconde, travail gardé en `storage.session` pendant l'analyse, « Annuler l'analyse », reprise
  après rechargement.
- **Seuils remesurés** (avec l'échéance réelle) : texte dense 10, 15 et 20 pages en 22,2, 48,3 et 73,5 s ; numérisé 10 et 15 pages en
  45,6 et 68,1 s. **`MAX_PDF_ANALYSIS_CHARS` relevé de 45 000 à 60 000 (proposé)**.
- **Seccomp** : `sendmsg`, `epoll_wait`, `open`, `sysinfo` ajoutés (méthode d'audit du README, aucun appel sensible).

**Modifications sous accord** (D4, `docker-compose.yml`) : `MAX_DETECTION_SECONDS` et `DETECTION_KILL_MARGIN_SECONDS` passées à `app` ;
`MAX_PDF_ANALYSIS_CHARS` par défaut 60 000 ; routeur `app-analysis` (120 par minute et par utilisateur, rafale 60). Hors dépôt : image
`app` reconstruite (retour arrière `obfusk8-local:avant-final2-app`) ; `.env` modifié le temps des mesures puis rétabli (copies dans
`~/.cache/obfusk8-firefox/`).

**Choix proposés (à valider)** : D-079 points 1 à 7.

**Écarts** :
- J'avais écrasé par erreur `app/tests/test_document_worker.py` (tests d'EXT-07) en créant mes tests ; restauré avant tout commit, mes
  tests sont dans `test_document_child_process.py`.
- La suite exécute la détection dans le processus du test (attribut réservé aux tests) : les tests qui observent la détection (valeurs
  lues, appels à l'OCR) le demandent ; le vrai processus fils est couvert par `test_document_child_process.py` et sur la pile.
- Le banc `e2e_documents_api.py flow` utilise un jeton de 5 min et peut le voir expirer pendant les cas OCR longs (403 d'oauth2-proxy),
  préexistant ; il a passé 51/51.
- `CLAUDE.md` du serveur mentionne 45 000 (`MAX_PDF_ANALYSIS_CHARS`) : diff au compte rendu de clôture, non appliqué.

**Résultats de clôture, groupe lent compris** (observé, 2026-12-21) :

| Vérification | Résultat |
|---|---|
| Suite serveur | 1 038 passés |
| `check` / `browser` / `browser-firefox` (`SLOW=1`) | 208 / 100 / 29 et 29 (ESR, stable) |
| Banc `tokens` / erreurs d'authentification | 60/60 / 0 échec |
| Corpus principal / secrets | 0,983 sous chaque thème / 21/21, 0 faux positif |
| Zones des documents | 16 combinaisons, aucune zone perdue (`doc-zones-20261221T003700`) |
| 8 cas web | 8/8, aucune valeur exposée |
| `e2e_documents_api.py flow` | 51/51 |
| `e2e-lab` / `e2e-lab-firefox` (`SLOW=1`) | 6/6 / 3/3 par version |
| Journaux sans contenu | 0 sur 633 |

## Lot 3 — Images insérées dans les pages texte (`final/3-images`, serveur ; message de l'extension)

**Fait** : lecture des images d'une page texte dans la région où elle les affiche (placement, recadrage, rotation), par `page_reading` ;
valeur trouvée : zone, page reconstruite en image au fichier final ; texte mal lu : refus en nommant la page ; sans texte lisible :
confirmation de l'agent (D-073) ; très petites images signalées ; coût d'analyse par surface couverte. Vérifié sur le fichier final par
OCR réel (image placée, tournée, recadrée). Choix proposés : D-080.

**Écarts** : deux tests de `test_pdf_pages.py` adaptés (l'étiquette d'une page texte est désormais lue, plus « non analysée ») ;
constat nouveau **EXT-81** (partie cachée d'une image recadrée conservée quand sa partie visible ne contient aucune valeur ; préexistant),
décision à prendre.

**Résultats de clôture** (observé, 2026-12-21) : serveur 1 046 ; `check` 208 ; `browser` 99 (+1 lent) ; Firefox 27 (+2) par version ;
`tokens` 60/60 ; erreurs d'authentification 0 ; corpus 0,983 ; secrets 21/21 ; 16 combinaisons de zones, aucune perdue ; 8 cas web ;
API documents 51/51 ; `e2e-lab` 5 (+1 lent) ; `e2e-lab-firefox` 3/3 par version ; journaux sans contenu.

## Lot 4 — Journal des événements de sécurité (`final/4-events`, serveur et extension)

**Fait** : route `POST /api/v1/events` (`app/events_api.py`, `ENABLE_SECURITY_EVENTS`, désactivée par défaut) ; journal dédié
`security-events.log` (rotation chaque nuit, 30 jours par défaut **à fixer par la DPO**) ; événements `warned_bypass`,
`host_access_removed`, `host_access_restored`, `policy_invalid` (extension) et `image_confirmation` (serveur, à la finalisation,
lié à `audit.log` par l'identifiant du travail). Extension : envoi par le service d'arrière-plan avec le jeton, file bornée en
`storage.session`, effacée par l'effacement complet. Note d'information des agents proposée (FR/EN). Choix proposés : D-081
(serveur), D-031 (extension).

**Modifications sous accord (D-078)** :
- D1 `oauth2-proxy/oauth2-proxy.cfg` : gabarits `auth_logging_format` et `request_logging_format` sans `Username` ni `Message`
  (EXT-67 ✅ : 0 courriel, 0 nom d'utilisateur dans les journaux de tous les conteneurs) ;
- D4 `docker-compose.yml` : variables `ENABLE_SECURITY_EVENTS`, `SECURITY_EVENTS_RETENTION_DAYS` ; routeur `app-events` et
  intergiciels `events-ratelimit` (30 par minute et par utilisateur, rafale 20) et `events-bodylimit` (1 Kio).
- Hors dépôt : `.env` du laboratoire, `ENABLE_SECURITY_EVENTS=true` (sauvegarde `~/.cache/obfusk8-firefox/env.avant-lot4`) ;
  étiquette de retour arrière `obfusk8-local:avant-final4-app`.

**Tests** : serveur `test_events_api.py` (18) et confirmation d'image au journal ; extension `security-events.test.ts` (6),
contournement en mode averti (Chromium) et retrait d'autorisation (Firefox), attentes vérifiées en échec une fois (5,7 s et 10 s) ;
banc `e2e_extension_oidc.py events` sur la pile (9/9) ; `check_security_events_journal.py` (lignes conformes, aucun mot témoin).

**Défaut trouvé par les tests et corrigé avant le commit** : un serveur injoignable (statut 0) était traité comme un refus,
l'événement aurait été perdu.

**Limites** (D-031) : sans connexion, les événements attendent en mémoire et sont perdus à la fermeture du navigateur ; le retrait de
l'autorisation du serveur n'est envoyé qu'une fois celle-ci rétablie.

**Résultats de clôture** (observé, 2026-12-21) : serveur 1 065 ; `check` 214 ; `browser` 99 (+1 lent) ; Firefox 27 (+2) par version ;
`tokens` 60/60 ; événements 9/9, journal 4 lignes conformes ; 0 identifiant direct dans les journaux ; erreurs d'authentification 0 ;
corpus 0,983 ; secrets 21/21 ; 16 combinaisons de zones, aucune perdue ; 8 cas web ; API documents 51/51 ; `e2e-lab` 5 (+1 lent) ;
`e2e-lab-firefox` 3/3 par version ; journaux sans contenu.

**Écart de méthode** : `browser` et `browser-firefox`, lancées en parallèle par mon script de clôture, ont compilé en même temps
dans `build/` de l'extension (chaque suite le vide d'abord) : échec de construction de `browser` (`ERR_MODULE_NOT_FOUND`), sans
rapport avec le code ; relancée seule, verte. Les deux suites tournent désormais l'une après l'autre. Le `CLAUDE.md` de l'extension
cite « Firefox ESR et la version stable » comme exemple de suites parallèles : c'est sûr dans un seul `browser-firefox` (versions
enchaînées), pas avec deux commandes séparées ; précision proposée au lot 7.

## Lot 5 — Retiré (D-083) ; à la place : contenu caché des fichiers finaux (`final/5-contenu-cache`, serveur et extension)

**Fait** : audit par mot témoin de chaque emplacement caché d'un PDF et d'un DOCX, vérifié sur le fichier final (`hidden_content.py`,
D-082) ; EXT-81, EXT-82 et EXT-84 résolus ; graphiques et SmartArt retirés sauf choix de l'agent, confirmation revérifiée par le serveur
(`docx_objects.py`, EXT-83, D-084, extension D-032). EXT-85 ouvert (limites restantes). Fichiers à vérifier dans Word :
`~/obfusk8-test-manuel/docx/` (`tools/manual_docx.py`) ; tous s'ouvrent dans LibreOffice 26.8 ; **Word non testé**.

**Écart** : une première clôture a été interrompue (le code allait changer) ; ses résultats partiels sont gardés dans
`benchmarks/results/`. Aucune modification sous accord. Retour arrière : `obfusk8-local:avant-final5-app`.

**Résultats de clôture** (observé, 2026-12-21) : serveur 1 129 ; `check` 216 ; `browser` 100 (+1 lent) ; Firefox 27 (+2) par version ;
`tokens` 60/60 ; événements : 0 échec, journal conforme ; erreurs d'authentification 0 ; corpus 0,983 ; secrets 21/21 ; 16 combinaisons
de zones, aucune perdue ; 8 cas web ; API documents 51/51 ; `e2e-lab` 5 (+1 lent) ; `e2e-lab-firefox` 3/3 par version ; journaux sans
contenu.

## Lot 6 — Mises à jour de sécurité (`final/6-securite`, serveur et extension)

**Fait** : correctifs de sécurité seulement (D-085) : starlette 1.11.2, urllib3 2.8.1, lxml 6.2.1, python-multipart 0.0.37,
PyYAML 6.0.5, pydantic 2.14.4, websockets 17.4 ; base Python reconstruite (même 3.14.11) ; docker-socket-proxy 3.4 ; Keycloak
26.8.4 (laboratoire, volume sauvegardé avant) ; EXT-71 (`aliasheadersstrategy=delete`, vérifié derrière Traefik) ; EXT-64
(reformatage global, arbres syntaxiques identiques) ; `/api/audit` ne déclare plus de paramètre d'URL (EXT-87, atténuation).
Extension : Firefox stable 162.0.2 pour les tests (archive vérifiée par signature).
**EXT-86** (angle mort de la veille) : trivy et OSV ne voyaient pas des avis HIGH publiés par les projets ; `tools/dependencies/advisories.py`
les lit. Son passage complet (observé, 2026-12-21) : anyio (sans correctif, non atteint), FastAPI (EXT-87), Pillow LOW (backlog), et
deux faux positifs (plage déclarée sans borne haute) corrigés dans l'outil, test écrit avant.
**État daté** : `DEPENDENCIES.md`, « État des vulnérabilités au 2026-12-21 » ; trivy sur toutes les images : 0 corrigeable dans les
nôtres ; Traefik (EXT-73) et oauth2-proxy (EXT-72) gardent des HIGH sans image amont corrigée ; Keycloak à part (laboratoire).

**Reste à décider** : FastAPI 0.163.2 impose `opentelemetry-api`, nouvelle dépendance de production (§6, §9) : non montée (EXT-87).
PyMuPDF 2.3 et Presidio 2.2.366 : backlog d'après le pilote (aucune vulnérabilité ne les impose).

**Contrôles** (observé) : appels système audités sous `app-audit.json` pendant l'API documents et le flux web : aucun ; retour arrière
`docker-compose.rollback-final6.yml` essayé (images `avant-final6`, `Seccomp: 2`, événements 0 échec), puis images du lot remises.

**Résultats de clôture avec le groupe lent** (observé, 2026-12-21) : serveur 1 133 ; `check` 216 ; `browser` 101 ; Firefox 29 par
version ; `tokens` 60/60 ; événements : 0 échec, journal conforme (20 lignes) ; 0 identifiant direct ; erreurs d'authentification 0 ;
corpus 0,983 ; secrets 21/21 ; 16 combinaisons de zones, aucune perdue ; 8 cas web ; API documents 51/51 ; `e2e-lab` 6 ; `e2e-lab-firefox`
3/3 par version ; journaux sans contenu. Bancs identiques à la clôture précédente.

## Lot 7 — Clôture (`final/7-cloture`, serveur ; extension sans changement)

**Fait** : dossier de préparation du pilote par interlocuteur, avec formation et limites, risques à relire, « Maintien en condition
de sécurité » (§8) et revue classée de tous les constats ouverts (§9, classement proposé) ; périmètre du pentest ; guide de déploiement
du pilote FR/EN (maintien en condition de sécurité, nom du projet, chemins, mémoire de l'hôte) ; notes de version proposées (serveur
`0.2.0-rc.1`, extension `0.2.0`, aucune étiquette créée) ; liens dans les deux README.
**Proposé, non appliqué** : diffs des deux `CLAUDE.md` (MAX_PDF_ANALYSIS_CHARS 60 000, Keycloak 26.8.4, `-final6`, `ruff format`
toujours sur une liste de fichiers, avis des projets dans la veille, `build/` partagé entre suites de l'extension).

**Résultats de clôture avec le groupe lent** (observé, 2026-12-21) : serveur 1 139 ; `check` 216 ; `browser` 101 ; Firefox 29 par
version ; `tokens` 60/60 ; événements : 0 échec, journal conforme ; 0 identifiant direct ; erreurs d'authentification 0 ; corpus 0,983 ;
secrets 21/21 ; 16 combinaisons de zones, aucune perdue ; 8 cas web ; API documents 51/51 ; `e2e-lab` 6 ; `e2e-lab-firefox` 3/3 par
version ; journaux sans contenu.

## Lot 7 bis — Décisions humaines du 2026-12-22 (`final/7-cloture`, serveur ; D-086)

**Fait** :
- **`/api/audit` réservée** (EXT-88) : groupes `AUDIT_ADMIN_GROUPS` (`app/audit_access.py`), fermée par défaut ; en-tête
  `X-Auth-Request-Groups` ajouté au forwardAuth ; routeur `app-audit` sans `oauth2-errors`, limites de débit et de corps ; variable
  dans `docker-compose.yml` et les `env.*.example` ; groupe de laboratoire (`keycloak/lab/apply-audit-admin.sh`) ; guides FR/EN.
  Banc `e2e_audit_access.py` : 4 échecs sur la pile du lot 6 (agent 200, en-tête forgé compris), 0 après correction.
- **FastAPI 0.163.2 et `opentelemetry-api` 1.46.2** (EXT-87) : conditions de l'accord vérifiées, consignées dans `DEPENDENCIES.md`.
- **Diffs des `CLAUDE.md`** appliqués (`faa961c` côté serveur, `0aa02c2` côté extension).
- Retour arrière : `docker-compose.rollback-final7.yml` (image `obfusk8-local:avant-final7-app`), essayé : `Seccomp: 2`, 0 échec.

**Résultats** (observé, 2026-12-22) :
- capture réseau dans l'espace d'`app` : seulement l'analyseur et le DNS interne (pour `presidio-analyzer`) ; aucune autre destination ;
- seccomp en mode audit pendant les bancs : aucun appel audité ;
- mode fermé (variable vide) : 403 pour tous, 0 échec ;
- clôture avec le groupe lent : serveur 1 162 (13 avertissements, dont un nouveau : dépréciation dans `opentelemetry-api`) ;
  `check` 216 ; `browser` 101 ; Firefox 29 par version ; `tokens` 60/60 ; événements 0 échec, journal conforme ; 0 identifiant
  direct ; erreurs d'authentification 0 ; corpus 0,983 ; secrets 21/21 ; 16 zones sans perte ; 8 cas web ; API documents 51/51 ;
  `e2e-lab` 6 ; `e2e-lab-firefox` 3/3 par version ; journaux sans contenu ;
- trivy, toutes les images en service et busybox (2026-12-22) : `app` 0 HIGH ou CRITICAL corrigeable, 85 sans correctif Debian ;
  reste identique au 2026-12-21 (Traefik 3 et oauth2-proxy 5, sans version qui corrige, EXT-72 et EXT-73) ;

**Validé le 2026-12-22** : points 1 et 2 (EXT-87, EXT-88) ; complément de `CLAUDE.md`, appliqué (`74bbccb`) ; commit `1b0b29f` non testé seul et premières
millisecondes du démarrage hors capture : acceptés.

EXT-85 : limites acceptées (🟡) le 2026-12-22.

**Reste** : relecture humaine de D-085 et du §9 du dossier pilote ; contrôle des DOCX dans Word.

## Lot 7 ter — Corrections du dossier de préparation du pilote (décision humaine du 2026-12-22, D-087)

**Fait** : distribution de l'extension par hébergement interne et garde de la clé de signature (dossier, guide FR/EN,
`extension-oidc` FR/EN) ; groupes affectés à l'application et NTP (Entra ID) ; journaux d'oauth2-proxy décrits par cas, §3 et §4
cohérents ; `LICENSE` repris d'`origin/main` ; juridique réduit aux conditions des services d'IA ; formation complétée ; dates alignées
sur le 2026-12-22 ; §9 validé ; **version anglaise du dossier créée** (`docs/pilot-preparation.md`), elle n'existait pas.

**Observé** :
- `LICENSE` d'`origin/main` identique, octet pour octet, au texte officiel de l'AGPL-3.0 (gnu.org et copie Debian, même SHA-256) ;
  120 en-têtes « or any later version », 2 SPDX `AGPL-3.0-or-later` ; extension cohérente (même `LICENSE`, 88 en-têtes SPDX) ;
- journal d'oauth2-proxy du laboratoire (2 050 lignes) : 6 lignes avec un courriel, toutes dans le journal standard (4 audiences
  refusées, 2 courriels non vérifiés d'un jeton) ; lignes `[AuthSuccess]` et `[AuthFailure]` sans identité ; journal de Traefik :
  0 courriel ;
- Entra ID (Microsoft Learn, lu le 2026-12-22) : 200 groupes au plus dans un JWT ; « Groups assigned to the application »
  (`ApplicationGroup`) évite le débordement, exige une licence P1, sans appartenance indirecte.

**Écarts signalés** :
- photo floue : seule une page de PDF est refusée (D-071) ; une image (JPEG, PNG) floue demande une confirmation (D-073). Le dossier
  décrit le comportement réel ;
- la phrase sur le courriel non vérifié lors d'une connexion est déduite du format de la ligne observée (vide pour un compte sans
  courriel) : non reproduite avec un courriel non vérifié ;
- dépôt de l'extension, non modifié : `docs/configuration.md` et `.en.md` parlent encore d'« identifiant attribué par la boutique », et
  aucun outil ne produit le paquet signé (CRX) ni le manifeste de mise à jour ;
- sans en-tête de licence : `app/branding.py`, `app/run-tests.sh`, `generate-secrets.sh`, `benchmarks/collect_stack_info.sh`,
  `traefik/generate-lab-cert.sh` (et des fichiers de configuration) ; le paragraphe « Licence » de `README.md` est en anglais.
- `origin/main` porte aussi `7a7908e` (icône `docs/obfusk8-icon-256.png`), absent de la branche.

**Reste** : EXT-05 proposé en ✅ (à valider) ; D-085 ; DOCX dans Word.

## Décisions du 2026-12-22, suite (D-088 ; serveur `chore/decisions-2026-12-22`, extension `feat/distribution-interne`)

**Fait** : `final/*` supprimées (toutes fusionnées) ; crochets git dans les deux dépôts ; EXT-05 ✅ (en-têtes, README, icône `7a7908e`
reprise) ; courriel non vérifié reproduit ; condition P1 et repli par rôles d'application ; distribution interne de l'extension (outil,
tests, guide FR/EN).

**Observé** :
- crochets : aucun n'existait (cause des trois commits sur `feat/text-api`). Sur `main` et `feat/text-api` (serveur), `main`
  (extension) : `commit`, `commit --no-verify`, `cherry-pick`, `revert`, `rebase`, `merge --no-ff` refusés ; `merge --ff-only` permis.
  `core.hooksPath=tools/git-hooks` écarté : sur une branche sans ces fichiers, aucun crochet ne s'exécutait ; installés dans `.git/hooks`
  (`tools/git-hooks/install.sh`) ;
- image `app` reconstruite avec le cache : seul `branding.py` diffère ; suite serveur 1 162, verte ;
- courriel non vérifié : connexion refusée, une ligne du journal standard d'oauth2-proxy avec le courriel en clair, pas de
  `[AuthFailure]` ; compte temporaire supprimé ;
- Entra ID sans P1 : affectation de groupes exige P1 ou P2 ; oauth2-proxy v7.15.6 remplit les groupes de la session depuis
  `oidc_groups_claim` et refuse la connexion si l'appel à Graph d'un débordement échoue ;
- distribution interne : voir `docs/phase-distribution-interne-report.md` de l'extension (installation réelle par la stratégie dans
  Chromium, paquet altéré refusé).

**Supposé, non vérifié** : affectation d'utilisateurs à un rôle sans P1 ; `X-Auth-Request-Groups` alimenté par `oidc_groups_claim` ;
installation sous Windows et Edge (test manuel d'Edge).
