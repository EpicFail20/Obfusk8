# Traçabilité des dépendances

Registre tenu selon `CLAUDE.md` §6 : toute dépendance ajoutée, mise à jour ou touchée y figure, avec la dernière version stable observée
**à la source** au moment du travail, le résultat d'audit et la licence. Licence du projet : en-têtes et README annoncent l'AGPL-3.0,
le fichier `LICENSE` contient la GPL-3.0 (EXT-05) ; toutes les licences ci-dessous (MIT, Apache-2.0) sont compatibles avec l'une et l'autre.

## Phase 1 — API texte (2026-10-02)

### Production (image `app`)

**Aucune dépendance de production ajoutée ni mise à jour.** Le nouveau code (`app/text_api.py`, `app/text_api_models.py`) utilise directement
deux paquets déjà présents dans l'image comme dépendances de FastAPI ; ils sont listés ici parce qu'ils sont désormais « touchés ».
Aucune revalidation du profil seccomp n'est donc due à une dépendance (le nouveau chemin de code a été testé sous `app-enforce.json`).

| Paquet | Version dans l'image | Dernière stable observée (PyPI, 2026-10-02) | Audit | Licence | Remarque |
|---|---|---|---|---|---|
| anyio | 4.15.1 | 4.15.1 (publiée le 2026-09-05) | OSV : aucune vulnérabilité | MIT | Dépendance de Starlette ; `CapacityLimiter`, `to_thread`, `fail_after` |
| pydantic | 2.13.5 | 2.13.5 (publiée le 2026-08-28) | OSV : aucune vulnérabilité | MIT | Dépendance de FastAPI ; modèles stricts du contrat |
| pydantic-core | 2.46.5 | — (épinglée par pydantic) | OSV : aucune vulnérabilité | MIT | |

Audit de l'environnement installé dans l'image reconstruite (`pip-audit --path /usr/local/lib/python3.12/site-packages`, service OSV,
37 distributions) : **une seule** distribution vulnérable, `pip` 25.0.1, fournie par l'image de base `python:3.12-slim`
(12 identifiants PYSEC, corrigés à partir de 26.2) — préexistante, hors périmètre, consignée en EXT-24.

### Développement (jamais dans l'image)

Fichiers : `app/requirements-dev.in` (versions de premier niveau) et `app/requirements-dev.txt` (verrou complet, 44 paquets, empreintes SHA-256,
généré par `pip install --dry-run --report` avec le Python 3.12 de l'image ; méthode en tête du fichier). Installation uniquement dans un
environnement isolé : `pip install --require-hashes --no-deps -r requirements-dev.txt` (décision D-016).

| Paquet | Version retenue | Dernière stable observée (PyPI, 2026-10-02) | Audit | Licence | Remarque |
|---|---|---|---|---|---|
| ruff | 0.16.10 | 0.16.10 (2026-10-01) | pip-audit (OSV) : aucune vulnérabilité sur le verrou complet | MIT | Lint et format, fichiers nouveaux seulement |
| mypy | 2.4.0 | 2.4.0 (2026-10-01) | idem | MIT | Strict sur les modules nouveaux |
| bandit | 1.9.4 | 1.9.4 (2026-02-25) | idem | Apache-2.0 | |
| pytest | 9.1.1 | 9.1.1 (2026-06-19) | idem | MIT | Même version que celle présente dans l'image (EXT-09) |
| pytest-cov | 7.1.0 | 7.1.0 (2026-03-21) | idem | MIT | |
| coverage | 7.16.2 | 7.16.2 (2026-09-27) | idem | Apache-2.0 | Sa base SQLite échoue sous `app-enforce.json` : couverture mesurée sans seccomp, suite fonctionnelle sous seccomp |
| pip-audit | 2.10.1 | 2.10.1 (2026-06-10) | idem | Apache-2.0 | |
| regex | 2026.7.10 | 2026.9.29 (2026-09-29) — **non retenue** (D-017) | OSV : aucune vulnérabilité pour 2026.7.10 | Apache-2.0 AND CNRI-Python | Même version que dans `presidio-analyzer`, pour tester les motifs avec le même moteur |

Sources : API JSON de PyPI (`https://pypi.org/pypi/<paquet>/json`, champ `info.version`, hors préversions), API OSV (`https://api.osv.dev/v1/query`).

### Outils d'analyse exécutés hors dépôt (étape F)

| Outil | Version retenue | Dernière stable observée (2026-10-02) | Source | Remarque |
|---|---|---|---|---|
| trivy | 0.75.0, image `aquasec/trivy@sha256:af6acf9a6b85dfe389a1941505c0ce9efef52a4719635e1a962f022a3d855daa` | 0.75.0 (publiée le 2026-10-01) | API GitHub des versions d'aquasecurity/trivy ; condensat par `docker buildx imagetools inspect` | Conteneur jetable, mémoire limitée à 800 Mo, cache et archive d'image sur disque (pas dans le tmpfs `/tmp`, voir EXT-25). Résultat : EXT-33 |

## Phase 2 — serveur prêt pour un pilote (2026-10-04)

### Production (image `app`)

**Aucune dépendance de production ajoutée ni mise à jour.** Le nouveau module `app/text_normalization.py` n'utilise que la bibliothèque
standard (`unicodedata`, `re`, `dataclasses`) ; le fil d'exécution dédié aux documents utilise `concurrent.futures` et `asyncio` (bibliothèque
standard). Aucun appel système ajouté au profil seccomp : suite de tests et bouts en bout exécutés sous `app-enforce.json`.

Audit de l'environnement installé de l'image de test (image de référence de la phase, seuls les fichiers modifiés remplacés ;
`pip-audit --path /usr/local/lib/python3.12/site-packages --vulnerability-service osv`, 2026-10-04) : une seule distribution vulnérable,
`pip` 25.0.1 de l'image de base (12 identifiants PYSEC), inchangé depuis la phase 1 (EXT-24, hors périmètre).

### Développement (jamais dans l'image)

Verrou `app/requirements-dev.txt` inchangé. `pip-audit -r app/requirements-dev.txt --no-deps` (service OSV, 2026-10-04) : aucune vulnérabilité connue.

### Outils et artefacts de mesure exécutés hors dépôt

| Élément | Version retenue | Dernière stable observée (2026-10-04) | Source | Remarque |
|---|---|---|---|---|
| trivy | 0.75.0, `aquasec/trivy@sha256:af6acf9a6b85dfe389a1941505c0ce9efef52a4719635e1a962f022a3d855daa` | 0.75.0 (publiée le 2026-10-01) | API GitHub des versions d'aquasecurity/trivy ; condensat par `docker buildx imagetools inspect` | Conteneur jetable, mémoire limitée à 800 Mo, archive et cache sur disque. Image `app` de test : 79 HIGH/CRITICAL dans les paquets Debian (EXT-33, 1 corrigeable), 0 dans les paquets Python |
| presidio-analyzer (roue PyPI) | 2.2.364, `presidio_analyzer-2.2.364-py3-none-any.whl`, SHA-256 `0a9eeb60ccc416c505367b4989d056becb84ef082703ee3361c046fb75941739` | 2.2.364 (API JSON de PyPI) | API JSON de PyPI, empreinte vérifiée au téléchargement | **Pas une dépendance** : seul `spacy_recognizer.py` en est extrait, pour l'image de mesure d'EXT-18 (sans filtre PROPN, sans étiquette, jamais poussée). Licence MIT (métadonnées de la roue : `License-Expression: MIT`) |

## Phase 2 bis — chaîne d'approvisionnement (2026-10-05)

Sources interrogées le 2026-10-05 : API GitHub (versions publiées, hors préversions), Docker Hub, quay.io, ghcr.io (`docker buildx imagetools
inspect` pour les condensats d'index), python.org, API JSON de PyPI, OSV. Licences : champ `license` de l'API GitHub, métadonnées des paquets.
Scans : `trivy` 0.75.0 (dernière version, 2026-10-01), HIGH et CRITICAL ; `pip-audit` 2.10.1 sur les environnements installés.

### Images

| Image | Version retenue | Condensat (index) | Dernière stable observée | trivy (image finale) | Licence | Remarque |
|---|---|---|---|---|---|---|
| `traefik` | v3.7.13 | `sha256:24841fe2…` | v3.7.13 (2026-09-04) | 0 | MIT | Inchangée, épinglée |
| `quay.io/keycloak/keycloak` | 26.8.0 | `sha256:b0f60d48…` | 26.8.0 (2026-10-01) | 6 HIGH sans correctif | Apache-2.0 | Depuis 26.0.8 (90 corrigeables dont CVE-2026-18963, prise de contrôle de compte) ; base H2 non migrable, royaume réimporté (D-040) |
| `quay.io/oauth2-proxy/oauth2-proxy` | v7.15.5 | `sha256:8498b0d0…` | v7.15.5 (2026-10-01) | 0 | MIT | Depuis v7.15.4 : GHSA-63jm-59jj-478j, GHSA-wr5q-7wxw-x568 |
| `tecnativa/docker-socket-proxy` | v0.5.0 | `sha256:1f5038b5…` | v0.5.0 (2026-07-27) | **6 HIGH corrigeables** (Alpine : openssl 3.5.7, pcre2 10.47) | Apache-2.0 | Pas de version amont plus récente ; accepté et surveillé (D-040, point 8) |
| `busybox` | 1.38.0 | `sha256:fd7dc986…` | 1.38.0 (2026-09-23) | 0 | GPL-2.0 | Tâche ponctuelle `chown`, aucun lien avec le code du projet |
| `python` (base de `app`) | 3.12-slim, Python 3.12.15, Debian 13 | `sha256:02108f5d…` | 3.12.15 (python.org, 2026-09-30) ; 3.14.8 existe | — | PSF-2.0 | 3.12 conservé (D-040, point 2) |
| `ghcr.io/data-privacy-stack/presidio-analyzer` (base de l'analyseur) | 2.2.364 | `sha256:ae8f6f11…` | 2.2.364 (2026-07-22) ; `2.2.364-distroless-preview` exclue (préversion) | — | MIT | Dépôt officiel (anciennement `microsoft/presidio`, même identifiant 132129752) |
| `ghcr.io/epicfail20/obfusk8-app` | 0.2.0-dev (local) | — (jamais publiée) | — | 77 sans correctif (dont 1 CRITICAL, libxml2) | AGPL-3.0 (en-têtes ; `LICENSE` : EXT-05) | 553 Mo (851 avant) |
| `ghcr.io/epicfail20/obfusk8-presidio-analyzer` | 0.2.0-dev (local) | — | — | 52 sans correctif | idem | |
| `ghcr.io/data-privacy-stack/presidio-anonymizer` | **retirée** | — | 2.2.364 | (113 HIGH/CRITICAL avant retrait) | MIT | Jamais appelée (EXT-20, D-040) |

### Paquets ajoutés ou touchés à la construction

| Paquet | Version | Empreinte | Dernière stable observée | Audit | Licence | Remarque |
|---|---|---|---|---|---|---|
| pip (construction seulement) | 26.2.1 | `sha256:71138adf…` | 26.2.1 (2026-08-04) | OSV : aucune | MIT | Installe les verrous, puis **désinstallé** des deux images (EXT-24) |
| anyio (analyseur) | 4.15.1 | `sha256:6152fdbb…` | 4.15.1 | OSV : aucune | MIT | Remplace 4.14.1 (CVE-2026-63374, CVE-2026-63349) |
| urllib3 (analyseur) | 2.8.0 | `sha256:0cf3cae5…` | 2.8.0 | OSV : aucune | MIT | Remplace 2.7.0 (CVE-2026-97687, CVE-2026-97689) |
| fr_core_news_md (analyseur) | 3.8.0 | `sha256:8a70d090…` | 3.8.0, seule version pour spaCy 3.8 | OSV : aucune | **LGPL-LR** | Même artefact qu'avant (`direct_url.json`) ; licence des ressources linguistiques, inchangée, à noter pour la conformité |
| uv (analyseur) | retiré | — | — | — | — | Binaire de construction de l'image amont (quinn-proto, rustls-webpki) |
| `app/requirements.lock` | 32 paquets, versions **inchangées** | toutes | voir ci-dessous | `pip-audit` : aucune | — | Ensemble transitif de `requirements.txt` rendu explicite, `--require-hashes --no-deps` |

Versions plus récentes publiées, **non appliquées** (mise à jour de dépendances de production non autorisée dans cette phase ; aucune
vulnérabilité connue dans les versions en place) : fastapi 0.142.2 (0.141.1), requests 2.34.2 (2.33.1), uvicorn 0.54.0 (0.35.0 ; touche
uvloop, revalidation seccomp nécessaire, EXT-11), websockets 17.2 (17.1), spaCy 3.8.16 (3.8.13, fournie par l'image Presidio ; changerait
la détection). À décider.

### Outils (jamais dans les images)

| Outil | Version | Condensat | Licence |
|---|---|---|---|
| `aquasec/trivy` | 0.75.0 | `sha256:af6acf9a…` | Apache-2.0 |
| `rhysd/actionlint` | 1.7.12 (2026-03-30) | `sha256:b1934ee5…` | MIT |

### Actions GitHub

| Action | Version | Commit | Licence |
|---|---|---|---|
| actions/checkout | v7.0.1 | `3d3c42e5…` | MIT |
| docker/login-action | v4.6.0 | `dbcb8138…` | Apache-2.0 |
| docker/metadata-action | v6.2.0 | `dc802804…` | Apache-2.0 |
| docker/build-push-action | v7.4.0 | `c3c9e263…` | Apache-2.0 |

## Phase 2 ter — mise à jour des dépendances (2026-10-06)

Méthode : `docs/maintenance-dependances.md`. Inventaire complet : `docs/archives/comptes-rendus/phase-2-ter-dependances.md`. Sources interrogées le 2026-10-06 :
API JSON de PyPI (`tools/dependencies/outdated.py`), API OSV, versions GitHub et notes de version, `docker buildx imagetools inspect`,
python.org. Scans des images finales : `pip-audit` 2.10.1 (OSV) sur les environnements installés, `trivy` 0.75.0 (HIGH, CRITICAL).
**Aucune nouvelle dépendance**. Licences relues sur PyPI (`license_expression`, à défaut `license` ou classificateurs) pour chaque paquet
mis à jour : MIT (gunicorn, filelock, setuptools, cloudpathlib, spacy), BSD-3-Clause (Werkzeug, tldextract, uvicorn, websockets),
BSD-2-Clause (wrapt), Apache-2.0 (phonenumbers, requests), Apache-2.0 AND CNRI-Python (regex, inchangée) ; compatibles avec l'AGPL-3.0
et la GPL-3.0 (EXT-05).

### Production — image `app`

| Paquet | Avant | Retenue | Dernière stable observée | Audit | Remarque |
|---|---|---|---|---|---|
| python (base) | 3.12.15, `02108f5d…` | 3.12.15, `ddb0207a…` | 3.12.15 (étiquette reconstruite) | trivy : 0 corrigeable | Lot 0 ; aucun paquet Debian ni Python changé |
| uvicorn (`[standard]`) | 0.35.0 | **0.54.0** | 0.54.0 (2026-09-25) | OSV : aucune | Lot 1 ; `--no-proxy-headers` (D-043) ; aucun appel système nouveau |
| websockets | 17.1 | **17.2** | 17.2 (2026-10-03) | OSV : aucune | Lot 1 ; tirée par `uvicorn[standard]` |
| requests | 2.33.1 | **2.34.2** | 2.34.2 (2026-05-14) | OSV : aucune | Lot 2 |
| fastapi | 0.141.1 | 0.141.1 | 0.142.2 (2026-09-30) | OSV : aucune | **Écart** D-043 point 1 (`opentelemetry-api` obligatoire, télémétrie active par défaut) |
| pydantic-core | 2.46.5 | 2.46.5 | 2.49.0 | OSV : aucune | Épinglée par pydantic 2.13.5 (dernière) |
| 28 autres paquets | — | inchangés | déjà les dernières | OSV : aucune | `app/requirements.lock` |

`pip-audit --path /usr/local/lib/python3.12/site-packages` sur l'image finale (`73b5a666…`) : *No known vulnerabilities found*.

### Production — image de l'analyseur

Environnement entier déclaré dans `presidio/analyzer-build/requirements.lock` (55 paquets et 2 modèles, empreintes), contrôlé à la
construction par `check_lock.py` (D-043 point 3). Base Presidio 2.2.364 inchangée (dernière, même condensat).

| Paquet | Avant | Retenue | Dernière stable observée | Audit (version avant) | Remarque |
|---|---|---|---|---|---|
| Werkzeug | 3.1.8 | **3.1.9** | 3.1.9 (2026-09-27) | **GHSA-g6x2-hccm-hh4m** (CVE-2026-102598, MODERATE, Windows) | Lot 4, correctif de sécurité |
| gunicorn | 25.3.0 | **26.2.0** | 26.2.0 sur PyPI (2026-08-24) ; 26.2.1 et 26.2.2 GitHub seulement | OSV : aucune | Lot 4, majeure acceptée (D-043) |
| filelock | 3.29.7 | **4.0.12** | 4.0.12 (2026-10-05) | OSV : aucune | Lot 4, majeure acceptée |
| setuptools | 83.0.0 | **84.0.0** | 84.0.0 (2026-08-08) | OSV : aucune | Lot 4, majeure acceptée |
| cloudpathlib | 0.24.0 | **0.26.0** | 0.26.0 (2026-10-02) | OSV : aucune (GHSA-r4f8-3xc4-c8vw corrigé en 0.25.0) | Lot 4 |
| pydantic / pydantic-core | 2.13.4 / 2.46.4 | **2.13.5 / 2.46.5** | 2.13.5 | OSV : aucune | Lot 4 |
| 16 autres (MarkupSafe 3.0.4, Pygments 2.21.0, annotated-doc 0.0.5, annotated-types 0.8.0, certifi 2026.7.22, charset-normalizer 3.5.2, click 8.5.0, idna 3.20, packaging 26.3, smart_open 8.0.2, srsly 2.5.4, tqdm 4.70.1, typer 0.27.2, typing-inspection 0.4.4, wrapt 2.5.0) | — | dernières | dernières | OSV : aucune | Lot 4 |
| spacy | 3.8.13 | **3.8.16** | 3.8.16 (2026-08-24) | OSV : aucune | Lot 5 ; `versions.json`, `detection_config` → `1a04111540221092` |
| regex | 2026.7.10 | **2026.9.29** | 2026.9.29 | OSV : aucune | Lot 5 ; copie de développement alignée (D-017) |
| phonenumbers | 9.0.34 | **9.0.40** | 9.0.40 (2026-09-24) | OSV : aucune | Lot 5 |
| tldextract | 5.3.1 | **5.4.0** | 5.4.0 (2026-10-03) | OSV : aucune | Lot 5 |
| numpy | 2.4.6 | 2.4.6 | 2.5.3 | OSV : aucune | Plafonnée par Presidio (`<2.5.0`) |
| thinc | 8.3.13 | 8.3.13 | 9.1.1 | OSV : aucune | Plafonnée par spaCy 3.8 (`<8.4.0`) |
| Python (base Presidio) | 3.12.13 | 3.12.13 | 3.12.15 | voir EXT-50 | D-043 point 5 |

`pip-audit` sur l'image finale (`878fa63b…`) : *No known vulnerabilities found* (modèles spaCy absents de PyPI, non audités).
Effet sur la détection : **nul** (qualité, secrets et zones identiques aux références hors empreinte).

### Développement (jamais dans les images)

regex 2026.7.10 → 2026.9.29 (D-017), ast_serialize 0.11.2 → 0.12.1, filelock 4.0.9 → 4.0.12, platformdirs 4.12.2 → 4.12.3 ; outils de
premier niveau déjà aux dernières versions. `pip-audit -r app/requirements-dev.txt` : aucune vulnérabilité.

### Images (trivy, images finales)

| Image | Corrigeables | Sans correctif | Remarque |
|---|---|---|---|
| app 0.2.0-dev (`73b5a666…`) | 0 | 76 HIGH, 1 CRITICAL | Inchangé (paquets Debian, EXT-33) |
| analyseur 0.2.0-dev (`878fa63b…`) | 0 | 52 HIGH | Inchangé |
| traefik v3.7.13, oauth2-proxy v7.15.5, busybox 1.38.0 | 0 | 0 | Dernières versions, condensats inchangés |
| keycloak 26.8.0 | 0 | 6 HIGH | Dernière version |
| docker-socket-proxy v0.5.0 | **6** | 0 | Toujours sans version amont (D-040 point 8) |

## Phase « Python » — analyseur sur notre base, Python 3.14 (2026-10-07)

Décisions : D-052. Sources interrogées le 2026-10-07 : python.org (API des versions), Docker Hub (`docker buildx imagetools inspect`),
API JSON de PyPI (versions, roues cp312/cp314 de chaque entrée des trois verrous, `requires_python`, licences), API OSV, versions GitHub
de `data-privacy-stack/presidio` et `explosion/spacy-models`, « What's New in Python 3.14 » et code de CPython v3.14.8
(`Objects/mimalloc/prim/unix/prim.c`). Scans des images finales : `pip-audit` 2.10.1 (OSV) sur les environnements installés,
`trivy` 0.75.0 (HIGH, CRITICAL). **Aucune nouvelle dépendance** : toutes les versions de paquets sont inchangées sauf gunicorn ;
seules les empreintes des roues compilées changent avec l'interpréteur.

### Images de base (paramètre unique `x-python-base` de `docker-compose.build.yml`)

| Image | Avant | Retenue | Dernière stable observée | Audit | Licence | Remarque |
|---|---|---|---|---|---|---|
| `python` (base de `app`) | 3.12-slim, 3.12.15, `ddb0207a…` | **3.14.8-slim**, `f85c5697…` | 3.14.8 (python.org, 2026-09-30) ; 3.15.0rc3 (préversion, exclue) | trivy : 0 corrigeable | PSF-2.0 | Lot 2 ; même Debian 13 ; `python:3.12-slim` reconstruite entre-temps (`05cda977…`), sans objet |
| `python` (base de l'analyseur) | — (image Presidio, Python 3.12.13) | **3.14.8-slim**, `f85c5697…` | idem | trivy : 0 corrigeable | PSF-2.0 | Lot 1 en 3.12.15 (`ddb0207a…`), lot 3 en 3.14.8 ; ferme EXT-50 |
| `ghcr.io/data-privacy-stack/presidio-analyzer` | 2.2.364, `ae8f6f11…` | **retirée** | 2.2.364 | — | MIT | Remplacée par la roue PyPI et les fichiers du serveur (`presidio/analyzer-build/server/`) |

### Production — image de l'analyseur (`presidio/analyzer-build/requirements.lock`, 56 paquets et 2 modèles)

| Paquet | Avant | Retenue | Dernière stable observée | Audit | Licence | Remarque |
|---|---|---|---|---|---|---|
| presidio-analyzer | 2.2.364 (code de l'image amont, non installé comme distribution) | **2.2.364**, roue `0a9eeb60…` | 2.2.364 (PyPI 2026-07-22, GitHub idem) | OSV : aucune | MIT | Lot 1 ; 179 fichiers identiques au code de l'image amont |
| gunicorn | 26.2.0 | **25.3.0** | 26.2.0 ; dernière 25.x : 25.3.0 (2026-03-27) | OSV : aucune ; `pip-audit` : aucune | MIT | Lot 1 ; contrainte `<26.0.0` de `presidio-analyzer[server]` (EXT-60, D-052 point 3) |
| 14 paquets compilés (blis, charset-normalizer, cymem, MarkupSafe, murmurhash, numpy, preshed, pydantic-core, PyYAML, regex, spacy, srsly, thinc, wrapt) | roues cp312 | **mêmes versions**, roues cp314 | inchangé | OSV : aucune | inchangées | Lot 3 |
| en_core_web_lg, fr_core_news_md | 3.8.0 | 3.8.0, mêmes empreintes | seules versions pour spaCy 3.8 | non audités (hors PyPI) | MIT (`en_core_web_lg`), LGPL-LR (`fr_core_news_md`), d'après leur `meta.json` | Fichiers installés identiques octet par octet ; GitHub ne publie aucun condensat (D-052 point 8). Licences inchangées (LGPL-LR déjà consignée en phase 2 bis) |
| curl (Debian) | présent (contrôle de santé amont) | **retiré** | — | trivy (image entière) : 52 → 44 HIGH sans correctif | — | Contrôle de santé en Python (D-052 point 2) |

`pip-audit --path /usr/local/lib/python3.14/site-packages` sur l'image finale : 58 distributions, *No known vulnerabilities found*.

### Production — image `app` (`app/requirements.lock`, 32 paquets)

Versions inchangées ; 8 roues compilées passent de cp312 à cp314 (charset-normalizer, httptools, lxml, pillow, pydantic-core, pyyaml,
uvloop, websockets ; PyMuPDF et watchfiles sont en `abi3`). `pip-audit` sur l'image finale : aucune vulnérabilité. Appels système :
aucun ajouté (`open` de mimalloc, refusé sans effet, `seccomp/README.md`).

### Développement (jamais dans les images)

`app/requirements-dev.txt` régénéré pour Python 3.14 (44 paquets, mêmes versions), installé dans `~/.cache/obfusk8-devtools`
(l'ancien, pour 3.12 : `~/.cache/obfusk8-devtools.avant-py314`). `pip-audit --path` sur ce répertoire : 44 paquets, aucune vulnérabilité.
`actionlint` 1.7.12 sur le workflow modifié : aucun constat.

### Images (trivy 0.75.0, images finales)

| Image | Corrigeables | Sans correctif | Taille | Remarque |
|---|---|---|---|---|
| app 0.2.0-dev (Python 3.14.8) | 0 | 76 HIGH, 1 CRITICAL | 544 Mo (541 avant) | Inchangé (paquets Debian, EXT-33) |
| analyseur 0.2.0-dev (Python 3.14.8) | 0 | 44 HIGH | 1,63 Go (2,03 avant) | 52 avant (curl retiré, base Python différente ; écart non ventilé) |

## Phase 3 — prototype de l'extension (2026-10-07)

**Aucune dépendance de production ajoutée ni modifiée** (`app/requirements.lock`, `presidio/analyzer-build/requirements.lock`
inchangés). L'image `app` est reconstruite pour le seul code (`text_api.py`, i18n) : trivy 0.75.0 identique à l'image d'avant
(76 HIGH, 1 CRITICAL, **0 corrigeable**, paquets Debian, EXT-33).

Outils utilisés hors des images, en conteneurs jetables (jamais dans le dépôt serveur) :

| Outil | Version | Épinglage | Rôle |
|---|---|---|---|
| `mcr.microsoft.com/playwright:v1.63.0-noble` | 1.63.0 (dernière, registre de Microsoft, 2026-10-07) | `sha256:eff16c30e6f3f4af0a03fa4b706120d5e9b0891c344a27d64559aff5900a4a27` | Prototype jetable de l'option 3, contrainte de noms de l'autorité du laboratoire, tests de l'extension |
| `libnss3-tools` (Ubuntu noble, `apt` dans le conteneur jetable) | version du dépôt Ubuntu au moment du test | non épinglé (outil de test éphémère) | `certutil` : autorité du laboratoire dans le magasin NSS de Chromium |
| OpenSSL de l'hôte | 3.5.7 | Debian | `traefik/generate-lab-cert.sh` |

Les dépendances de l'extension (TypeScript, Biome, Playwright…) sont tracées dans son dépôt (`obfusk8-extension/docs/DEPENDENCIES.md`).

## Phase « option 2 » — jeton OIDC de l'extension (2026-10-12)

**Aucune dépendance de production ajoutée ni mise à jour.** La vérification des jetons utilise les capacités existantes d'oauth2-proxy
(v7.15.5, image inchangée, condensat inchangé : `skip_jwt_bearer_tokens`, `extra_jwt_issuers`, `bearer_token_login_fallback`, vérifiées
dans la documentation officielle 7.15.x et le code source de la version en service) ; le retrait d'`Authorization` sur les routeurs web
utilise le middleware `headers` de Traefik 3.7 (image inchangée). L'application n'ajoute aucune bibliothèque JWT : elle ne vérifie pas le
jeton (oauth2-proxy l'a fait), elle contrôle seulement la présence de l'en-tête. Profil seccomp inchangé (suite et bouts en bout sous
`app-enforce.json`, `Seccomp: 2`).

| Outil | Version | Épinglage | Rôle |
|---|---|---|---|
| `kcadm.sh` (Keycloak 26.8.0, déjà en service) | 26.8.0 | image existante `sha256:b0f60d48…` | `keycloak/lab/apply-clients.sh` : clients de l'extension du laboratoire |
| Python et `requests` de l'image `app` | ceux de l'image | image construite | `benchmarks/e2e/e2e_extension_oidc.py` dans un conteneur jetable |
| OpenSSL de l'hôte | 3.5.7 | Debian | essai jetable de l'étape A (clés RSA de l'émetteur fictif, détruites) |

## Lot de sécurité des dépendances (2026-11-29, D-062 point 0)

Veille depuis le 2026-10-13, sources interrogées le 2026-11-29 : API JSON de PyPI (`tools/dependencies/outdated.py`), API OSV, GitHub
Advisory Database (API `advisories`), versions GitHub et notes de version, `docker buildx imagetools inspect`, Docker Hub, python.org.
Scans des images finales : `trivy` **0.76.2** (dernière version, 2026-11-05, `aquasec/trivy@sha256:8f6bb947…`, HIGH et CRITICAL) et
`pip-audit` 2.10.1 (OSV) sur les environnements installés. **Aucune nouvelle dépendance.** Licences relues sur PyPI : MIT-CMU (Pillow),
MPL-2.0 (certifi, inchangée) ; compatibles avec l'AGPL-3.0. Retour arrière : `docker-compose.rollback-secu1.yml`.

### Lot (a) — Pillow et certifi (images `app` et analyseur)

| Paquet | Image | Avant | Retenue | Dernière stable observée | Audit | Remarque |
|---|---|---|---|---|---|---|
| Pillow | `app` | 12.3.0 | **13.0.0** | 13.0.0 (2026-10-16) | 12.3.0 : 5 CRITICAL, 24 HIGH, 14 MODERATE (OSV, recoupés GitHub), corrigés en 13.0.0 seulement ; 13.0.0 : aucune | Version majeure validée (D-062) ; API retirées en 13.0 (`Image._show`, `get_child_images` sur `Image`, `fromarray(mode=)` changeant le type, PNG en mode `I`, `ExifTags.IFD.Makernote`) absentes du code ; aucune dépendance ajoutée |
| certifi | `app`, analyseur | 2026.7.22 | **2026.11.20** | 2026.11.20 (2026-11-20) | GHSA-6q48-6c7w-9gw2 (CRITICAL, autorités emSign compromises), corrigé en 2026.10.18 | Sans dépendance |
| Paquets Debian | `app`, analyseur | — | `apt-get upgrade` de la reconstruction | — | trivy `app` : 68 HIGH et 1 CRITICAL corrigeables de l'ancienne image (paquets Debian) disparus | Base `python:3.14.8-slim@f85c5697…` inchangée |

Contrôles : verrou de `app` régénéré par la méthode du §4 (seuls `pillow` et `certifi` changent), verrou de l'analyseur résolu sur
l'ensemble contraint (exact, 58 distributions, `check_lock` vert) ; empreintes des roues recoupées avec PyPI ; suite `app/run-tests.sh`
635 réussis ; trace sous `app-audit.json` (flux documents PDF, DOCX, CSV, image avec et sans thème, `e2e_text_api.py` 34/34,
`e2e_availability.py quota`, redémarrage propre) : seulement les appels connus (`open` de mimalloc, `io_uring_*`, `openat2` de runc),
**aucun ajout** ; zones des documents identiques à la référence du 2026-10-07 (`doc-zones-compare-20261129T092628.txt`, 16 combinaisons,
0 perdue, 0 étendue, 0 ajoutée) ; bancs de qualité et de secrets identiques aux références du 2026-10-07 (seules les métadonnées de pile
diffèrent).

| Image finale | trivy (HIGH/CRITICAL) | pip-audit | Remarque |
|---|---|---|---|
| `app` | 83 HIGH et 1 CRITICAL **sans correctif** (paquets Debian), 0 corrigeable | *No known vulnerabilities found* | Avant : 30 corrigeables dans Pillow, 69 dans les paquets Debian |
| analyseur | 53 HIGH sans correctif (Debian) ; 1 HIGH corrigeable : filelock 4.0.12 (GHSA-v4x8-3wr5-3wq8, local) | filelock (5 CVE, corrigées en 4.2.1), setuptools (GHSA-xmj3-9gf7-h52w, LOW) | Hors du lot validé : cadence habituelle (D-062 point 0) |

### Lot (b) — Traefik

| Image | Avant | Retenue | Condensat (index) | Dernière stable observée | trivy (HIGH/CRITICAL) | Licence | Remarque |
|---|---|---|---|---|---|---|---|
| `traefik` | v3.7.13 (`24841fe2…`) | **v3.7.20** | `sha256:8301d6f6…` | v3.7.20 et v3.8.0 (2026-11-23) | 0 (avant : 10 HIGH corrigeables, 3 Alpine et 7 Go) | MIT | Correctifs de la série 3.7 seulement ; 3.8.0 (mineure) laissée à la cadence habituelle. Avis HIGH corrigés qui nous concernent : GHSA-cp28-5662-543f (segments `/..;x/`), GHSA-fh26-gfpp-7xxx (SNI non vérifié en HTTP/2) ; les autres visent Kubernetes, NTLM/Negotiate, la compression ou FastProxy, non utilisés. Notes de version 3.7.14 à 3.7.20 lues : aucun changement de comportement par défaut (`global.aliasHeadersStrategy` ajouté en 3.7.17, sans effet s'il n'est pas défini, EXT-71) |

Contrôles : comptes 1 à 3 connectés, `/health` 200, `Seccomp: 2`, ports sur `BIND_ADDRESS` ; `e2e_text_api.py` 34/34 (limitation de débit
Traefik comprise : 20 × 200 puis 20 × 429) ; flux documents PDF, DOCX, CSV, image (`exposed=0`).

### Lot (c) — oauth2-proxy

| Image | Avant | Retenue | Condensat (index) | Dernière stable observée | trivy (HIGH/CRITICAL) | Licence | Remarque |
|---|---|---|---|---|---|---|---|
| `oauth2-proxy` | v7.15.5 (`8498b0d0…`) | **v7.15.6** | `sha256:c3415e86…` | v7.15.6 (2026-11-05) | 0 (avant : 7 HIGH corrigeables, 1 sans correctif, dépendances Go) | MIT | 18 CVE corrigées ; section « Breaking Changes » des notes de version vide. Correctifs qui touchent notre usage : 403 au lieu de 500 pour un ID token d'audience invalide au retour de connexion (#3583), `--oidc-groups-claim` respecté pour les jetons d'`--extra-jwt-issuers` (#3540, sans effet : aucun groupe exigé par cette voie) |

Contrôles : comptes 1 à 3 connectés, `/health` 200 ; `e2e_extension_oidc.py tokens` (vrais jetons du Keycloak du laboratoire) : 0 échec,
dont les 12 refus d'oauth2-proxy (autre audience, ID token, signature ou charge utile altérée, autre émetteur, chaîne non JWT) et le
renouvellement silencieux ; `check_tokens_not_logged.py` : 14 fragments cherchés dans 8 sources, 0 trouvé.

## Point 2 — Keycloak du laboratoire en HTTPS derrière Traefik (2026-11-29, D-062 point 2)

**Aucune nouvelle dépendance.** La confiance d'oauth2-proxy dans l'autorité du laboratoire utilise son option existante
`provider_ca_files` (v7.15.6 : `pkg/apis/options/legacy_options.go`, appliquée au transport HTTP commun dans
`pkg/validation/options.go`, donc aussi aux émetteurs supplémentaires de l'extension) ; la restriction de la console utilise le middleware
`ipAllowList` de Traefik 3.7 ; les certificats sont émis par `openssl` de l'hôte (`traefik/generate-lab-cert.sh`, déjà utilisé).

| Image | Avant | Retenue | Condensat (index) | Dernière stable observée | trivy (HIGH/CRITICAL) | Licence | Remarque |
|---|---|---|---|---|---|---|---|
| `keycloak` (laboratoire) | 26.8.0 (`b0f60d48…`) | **26.8.2** | `sha256:7e66a96e…` | 26.8.2 (2026-11-05) | 4 HIGH sans correctif (système) ; 1 HIGH corrigeable en amont : Guava 33.6.0 intégré (CVE-2026-102554, corrigé en 33.7.2), à suivre dans une prochaine version de Keycloak (avant : 2 CRITICAL et 11 HIGH corrigeables du système en plus) | Apache-2.0 | Correctifs de sécurité de 26.8.1 et 26.8.2 (notes de version lues : aucune action de migration requise). Même volume `keycloak-data-v26-8` (versions correctives) : sauvegarde `~/obfusk8-backups/keycloak-data-v26-8-avant-26.8.2-20261129.tar` (hors dépôt) ; démarrage observé : « migrated realm master to 26.8.2 », « migrated realm lab to 26.8.2 », comptes 1 à 3 connectés |

## Phase « EXT-46 et nouveau travail » — liste de prénoms de l'API texte (2026-12-18, D-064)

**Aucun paquet ajouté ni mis à jour.** Une **donnée** est ajoutée à l'image `app` : `app/name_hints_firstnames.txt`, liste des prénoms
utilisée par les indices de noms de l'API texte (`app/name_hints.py`, EXT-46). Seuls des prénoms : ni effectif, ni sexe, ni année.

| Donnée | Source | Édition | Empreinte de la source | Fichier dérivé | Licence | Remarque |
|---|---|---|---|---|---|---|
| Prénoms (minuscules, au moins 500 naissances de 1900 à 2025) | INSEE, « Fichier des prénoms », fichier national, `https://www.insee.fr/fr/statistiques/fichier/8595130/prenoms-2025-nat_csv.zip` | parue le 16/07/2026 (naissances 1900-2025), observée le 2026-12-18 | archive `sha256:4c3662bbc75a021a2203b9bed0beff7e85c7928779b88602814ed407cfee512e` | 5 287 prénoms, `sha256:157c76c3…` à la création (l'empreinte du fichier entre dans `detection_config` par `name_hints.VERSION`) | Licence Ouverte / Open Licence 2.0 (Etalab), métadonnées de data.gouv.fr (`license: lov2`, jeu « Fichier des prénoms depuis 1900 ») ; licence permissive, réutilisation libre avec mention de la source (portée en tête du fichier dérivé) | Dérivation déterministe et épinglée : `tools/firstnames/build_firstnames.py` refuse une archive d'une autre empreinte. Les prénoms rares sont déjà regroupés par l'INSEE (`_PRENOMS_RARES`, secret statistique) et retirés. Hors ligne : l'archive est téléchargée à la main, jamais par l'application |

Compatibilité avec l'AGPL-3.0 (supposée, à confirmer par l'humain) : la Licence Ouverte 2.0 est une licence de données permissive, compatible
avec CC-BY 2.0 et l'ODC-BY ; elle n'impose que la mention de la source, présente dans le fichier.

**Décision humaine du 2026-12-18 (D-065)** : licence validée, à deux conditions, appliquées :
- le fichier **reste sous Licence Ouverte / Open Licence version 2.0** (Etalab, `https://www.etalab.gouv.fr/licence-ouverte-open-licence`,
  adresse donnée par l'API des licences de data.gouv.fr, identifiant `lov2`) ; il n'est **pas** placé sous AGPL-3.0. Indiqué dans
  `NOTICE` (FR/EN), dans la section « Données tierces » / « Third-party data » des deux README et dans l'en-tête du fichier ;
- mention complète : INSEE, « Fichier des prénoms » (État civil), fichier national, naissances 1900-2025,
  `https://www.insee.fr/fr/statistiques/8595130` ; paru le 16/07/2026, **dernière mise à jour de la source : 16/07/2026** (page lue le
  2026-12-18 : « Paru le 16/07/2026 », aucune mise à jour ultérieure affichée) ; transformations : retrait du regroupement
  `_PRENOMS_RARES`, minuscules et forme NFC, naissances additionnées sur les sexes et les années (doublons fusionnés, un prénom par
  ligne), seuil de 500 naissances, tri ; ni effectif, ni sexe, ni année. À l'exécution : mots outils ignorés, formes sans accents
  ajoutées en mémoire.
- En-tête du fichier enrichi (régénéré depuis l'archive épinglée par `tools/firstnames/build_firstnames.py`) : **prénoms identiques**
  (5 287, `diff` des lignes hors commentaires vide), empreinte du fichier `sha256:47edbdbd0b6741db…` (était `157c76c3…`).
- Relecture par le service juridique de l'établissement (D-045) : à faire, risque jugé faible.

## Phase « maintenance de sécurité » (2026-12-18, D-065 point 4)

Branche `feat/maintenance-2026-12` (depuis `feat/ext46`). Versions et condensats vérifiés à la source le 2026-12-18 (versions GitHub,
`docker buildx imagetools inspect`) ; trivy (`aquasec/trivy@sha256:8f6bb947…`, base du jour) avant et après chaque lot ; compte rendu :
`docs/archives/comptes-rendus/phase-maintenance-report.md`. Retour arrière : `docker-compose.rollback-maint.yml` (testé dans les deux sens).

### Lot 1 — Traefik

| Image | Avant | Retenue | Condensat (index) | Dernière stable observée | trivy (HIGH/CRITICAL) | Licence | Remarque |
|---|---|---|---|---|---|---|---|
| `traefik` | v3.7.20 (`8301d6f6…`) | **v3.7.23** | `sha256:a403779c…` | v3.7.23 et v3.8.3 (2026-12-17) | 3 HIGH corrigeables dans Alpine, non atteignables (avant : 21 HIGH corrigeables, 13 Alpine et 8 Go) | MIT | 7 avis HIGH de Traefik corrigés (3.7.21 : GHSA-h422-c34x-hh7w, -m3gr-xf9r-m4pm, -mr26-95m4-7g93, -wggr-xpvg-397w ; 3.7.23 : GHSA-7vpc-68c2-vjw4, -h7j7-gm2j-mq6j, -jh7r-pf92-7jp8), aucun sur une fonction utilisée (options mTLS, routeurs TCP, plugins WASM, Kubernetes, compression). Restent busybox, busybox-binsh, ssl_client 1.38.0-r9 (CVE-2026-124747, corrigée en r12) : `wget` en FTP, jamais exécuté dans l'image ; aucune image Traefik publiée ne l'embarque (v3.8.3 identique) ; levée : prochaine image publiée |

Guide de migration lu (v3.7.21 à v3.7.23) : aucun changement sur notre configuration (ni `curvePreferences`, `compress`, `rootCAs`,
`caFiles`, transport serveur, plugin). Nouvel avertissement au démarrage (3.7.21) : options TLS « default » sans échange de clés
post-quantique, simple journal, comportement inchangé. L'avertissement `aliasHeadersStrategy` existait déjà (EXT-71).

Contrôles : comptes 1 à 3 connectés (compte 4 refusé, EXT-63), `Seccomp: 2` ; `e2e_text_api.py` 34/34 (limitation de débit Traefik
comprise) ; `e2e_extension_oidc.py tokens` 0 échec ; flux documents 8 cas (PDF, DOCX, CSV, image, sans thème et `medical`), `exposed=0`,
fichiers finaux téléchargés ; `check_no_content_in_logs.py` 0/633 ; `check_tokens_not_logged.py` 0/14 ; extension `e2e-lab` 3/3 ;
ports 80 et 443 sur `BIND_ADDRESS` seulement.

### Lot 2 — bases Debian de `app` et de l'analyseur, Python 3.14.11

| Image | Avant | Retenue | Condensat (index) | Dernière stable observée | trivy (HIGH/CRITICAL) | Licence | Remarque |
|---|---|---|---|---|---|---|---|
| `python` (base de `app` et de l'analyseur, `x-python-base`) | 3.14.8-slim (`f85c5697…`) | **3.14.11-slim** (Debian 13) | `sha256:03d49e06…` | 3.14.11 (2026-12-08) | voir les deux images construites | PSF-2.0 | Le prompt de phase autorise un correctif de sécurité de Python lui-même, signalé : 3.14.9 à 3.14.11 corrigent des CVE de Python (libexpat 2.11.0, `tarfile`, `ssl`, `socket.getaddrinfo`, `http.cookies`, croissance mémoire des connexions TLS d'`asyncio`…). Mêmes roues `cp314` : les trois verrous et les deux verrous de construction s'installent inchangés (`pip --require-hashes` dans la nouvelle base) |
| `app` (construite, sans cache) | 0.2.0-dev (`0bc3e379…`) | 0.2.0-dev | — | — | **0 corrigeable** ; 82 HIGH + 1 CRITICAL sans correctif Debian (`affected` 82, `fix_deferred` 1) (avant : 10 HIGH corrigeables, glibc, OpenSSL, shadow) | — | `apt-get upgrade` à la construction ; Python 3.14.11, expat 2.11.0, OpenSSL 3.5.10 ; pip-audit : aucune vulnérabilité |
| analyseur (construit, sans cache) | 0.2.0-dev (`413ebf60…`) | 0.2.0-dev | — | — | 0 HIGH Debian corrigeable ; 49 HIGH sans correctif Debian (avant : 10 HIGH Debian corrigeables) ; reste `filelock` (lot 3) | — | Paquets Python identiques à l'image précédente (liste `importlib.metadata`, `diff` vide) |

`versions.json` et `app/analyzer_versions.json` : `python` 3.14.11 (identiques, `cmp`) ; empreinte `detection_config` `0bb75f52…` →
`bccc2fef…`, reconnaisseurs inchangés (`51fa36be…`). Seccomp : trace complète sous `app-audit.json`, **un appel nouveau, `sysinfo` (99),
non ajouté** (mimalloc 2.5.2 de CPython 3.14.10, `seccomp/README.md`). Outils de développement réinstallés pour 3.14.11 dans
`~/.cache/obfusk8-devtools` (ancien répertoire : `~/.cache/obfusk8-devtools.avant-maint`).

Contrôles (observé) : `app/run-tests.sh` 817 sous `app-enforce.json` ; bancs de la pile **identiques** à la référence : qualité
`quality-20261218T141214` (résultats identiques octet pour octet à `quality-20261218T122835`, 0,983 sous chaque thème), secrets
`secrets-20261218T135357` (21/21, 0 faux), latence `latency-20261218T141805` (p95 2 000 caractères 78,7 ms contre 76,6 ; 20 000
caractères 1 027,4 ms, identique) ; banc dédié EXT-46 en processus identique (515/552, pièges 17/111, principal par thème, complémentaire,
secrets) ; zones du flux documents `doc-zones-20261218T143309` contre `doc-zones-20261218T131423` : 0 perdue, 0 étendue, 0 ajoutée ;
bout en bout (comptes, API texte 34/34, jeton 0 échec sur 43 vérifications, documents 8/8 `exposed=0`, journaux sans contenu ni jeton,
ports).

### Lot 3 — dépendances Python de l'analyseur (et outil de développement)

| Paquet | Avant | Retenue | Dernière stable observée (PyPI, 2026-12-18) | Audit | Licence | Remarque |
|---|---|---|---|---|---|---|
| `filelock` (analyseur, et `app/requirements-dev.txt`) | 4.0.12 | **4.6.2** | 4.6.2 (publiée le 2026-12-18) | pip-audit avant : 7 avis (CVE-2026-112939 et -112940, GHSA-v4x8-3wr5-3wq8, corrigées en 4.2.1 ; CVE-2026-144336, -144352, -144385, -144386, -144404, corrigées en **4.3.0**) ; après : aucun ; OSV 4.6.2 : aucun | MIT | Écart au prompt : 4.2.1 ne suffit plus, le minimum corrigé est 4.3.0. Seul dépendant : `tldextract` (`filelock>=3.0.8`, cache). Notes de version 4.0.13 à 4.6.2 lues : correctifs (verrous `Soft*`, `ReadWriteLock`, refus d'un fichier de verrou d'un autre compte sous `/tmp`), aucune suppression d'API. Version publiée le jour même : à surveiller au prochain cycle |
| `setuptools` (analyseur) | 84.0.0 | **84.2.1** | 84.2.1 (2026-10-20) | pip-audit avant : GHSA-xmj3-9gf7-h52w (corrigée en 84.1.0) ; après : aucun | MIT | Requis par spaCy et thinc |

Verrou régénéré dans `python:3.14.11-slim` selon le §4 de `maintenance-dependances.md` : mêmes versions en contraintes, ces deux paquets
à leur cible ; la résolution rend **exactement** l'ensemble contraint (56 paquets, aucun ajouté ni retiré ; modèles spaCy conservés à la
main). `git diff` du verrou : seules ces deux entrées. Construction : `pip check`, `check_lock.py` (58 distributions conformes).
**Reproductibilité** : deux constructions sans cache, même ensemble de 58 paquets et même contenu installé (empreinte des 5 382
fichiers hors `.pyc` : `db49aac9…` dans les deux). Outils de développement réinstallés (`filelock` 4.6.2).

trivy de l'analyseur : **0 HIGH ou CRITICAL corrigeable** ; 49 HIGH sans correctif Debian (`affected` 48, `fix_deferred` 1 : util-linux,
sqlite, systemd, ncurses, dpkg…) ; pip-audit : aucune vulnérabilité. Contrôles (observé) : bancs de la pile **identiques** à la
référence (`quality-20261218T150224` identique octet pour octet, `secrets-20261218T144406` 21/21, `latency-20261218T150814` p95 2 000
caractères 74,2 ms) ; banc EXT-46 en processus identique ; bout en bout et zones du flux documents : voir le compte rendu.

### Lot 4 — docker-socket-proxy

| Image | Avant | Retenue | Condensat (index) | Dernière stable observée | trivy (HIGH/CRITICAL) | Licence | Remarque |
|---|---|---|---|---|---|---|---|
| `tecnativa/docker-socket-proxy` | v0.5.0 (`1f5038b5…`, HAProxy 3.4.2) | **3.4** du 2026-12-13 (HAProxy 3.4.9) | `sha256:0467aabf…` | version v0.6.0 (GitHub, 2026-11-17), **sans image v0.6.0** : étiquettes de version dépréciées, seules `lts`, `latest` et `3.4` sont publiées, reconstruites chaque semaine | 3 HIGH corrigeables, non atteignables (avant : 22 HIGH corrigeables, Alpine : busybox, OpenSSL, musl, pcre2, zlib) | Apache-2.0 | Restent busybox, busybox-binsh, ssl_client (CVE-2026-124747, `wget` en FTP, jamais exécuté : seul HAProxy tourne). `3.4` plutôt que `lts` : reste sur HAProxy 3.4 quand `lts` changera de branche. Condensat à revérifier à chaque revue mensuelle |

**Configuration et droits comparés** (exigence : aucun droit de plus) :
- variables d'environnement par défaut de l'image : **identiques** (même liste, mêmes valeurs ; `POST=0`, `EXEC=0`…) ; script d'entrée
  identique ; notre configuration inchangée (`CONTAINERS=1`, `NETWORKS=1`, `EVENTS=1`, plus `PING` et `VERSION` par défaut) ;
- modèle HAProxy : chaque règle accepte aussi la variante Podman `/libpod/…` du même chemin, sous la même variable ; une règle refuse
  les routes Podman à risque (`/libpod/secrets/…/json`, export et import de volumes, `system/prune` et `check`, `images/scp`) ;
- **sonde** (38 requêtes, réseau interne jetable puis conteneur en service, mêmes variables) : réponses identiques à v0.5.0 pour tous
  les chemins Docker (6 lectures autorisées en 200, 11 lectures et toutes les écritures `POST`, `DELETE`, `PUT` en 403) ; écritures
  `/libpod/` toujours 403 ; **6 lectures `/libpod/` de nos catégories** (`_ping`, `version`, `containers/json`, `networks/json`,
  `events`, et `/v1.43/libpod/containers/json`) passent désormais le filtre et reçoivent **404 du moteur Docker** (l'API libpod n'existe
  pas sur Docker) au lieu de 403 du proxy. Aucun droit effectif ajouté sur cet hôte ; le filtre est un peu plus large en théorie (il le
  serait réellement sur un hôte Podman).

Contrôles : Traefik relit ses routes par le proxy (une erreur passagère `unexpected EOF` pendant le redémarrage, puis 200) ; comptes 1 à
3, API texte 34/34, jeton 0 échec, documents 8/8 `exposed=0`, journaux sans contenu ni jeton, ports sur `BIND_ADDRESS`.

### Lot 5 — Keycloak (laboratoire seulement)

| Image | Avant | Retenue | Condensat (index) | Dernière stable observée | trivy (HIGH/CRITICAL) | Licence | Remarque |
|---|---|---|---|---|---|---|---|
| `quay.io/keycloak/keycloak` | 26.8.2 (`7e66a96e…`) | **26.8.3** | `sha256:d4b6ba7b…` | 26.8.3 (GitHub, 2026-12-15) | 1 HIGH sans correctif (`will_not_fix` : CVE-2026-91403, défiance des AC intermédiaires eMudhra dans OpenJDK ; Keycloak ne contacte aucun service externe au laboratoire, `app-internal` sans sortie) (avant : 7 HIGH corrigeables, 6 système et 1 Java, plus le même sans correctif) | Apache-2.0 | Correctifs de sécurité de 26.8.3 : CVE-2026-18967 (SAML OneTimeUse), -97176 (`acr` essentiel contourné), -105302 (mappeur de note de session), -107604 (`view-clients` et secret client), -109082 (CIBA), -114438 (OTP). Même volume `keycloak-data-v26-8`, sauvegardé avant (`~/obfusk8-backups/keycloak-data-v26-8-avant-maint-20261218.tgz`, mode 600, Keycloak arrêté) ; migration automatique observée (« migrated realm master to 26.8.3 », « migrated realm lab to 26.8.3 ») |

Contrôles : comptes 1 à 3 connectés, `e2e_extension_oidc.py tokens` 0 échec, API texte 34/34, documents 8/8 `exposed=0`, journaux sans
contenu ni jeton ; restriction d'administration vérifiée depuis une adresse hors de `KEYCLOAK_ADMIN_ALLOWED_IPS` (pont Docker) :
`/admin/` et `/realms/master/` 403, `/realms/lab/…` 200 ; depuis l'hôte, dans la plage du laboratoire : 302 et 200 (attendu).
Avertissements au démarrage (fonctions dépréciées `identity-brokering-api:v1`, `twitter-broker:v1`, option `shouldAttachRoute`) :
journaux seulement.

### Lot 6 — oauth2-proxy

Aucune version corrective : v7.15.6 (2026-11-05) reste la dernière publiée (versions GitHub lues le 2026-12-18). Image inchangée
(`sha256:c3415e86…`). trivy : 7 HIGH « corrigeables » de Go (bibliothèque standard 5, `golang.org/x/net` 2), qu'aucune version
d'oauth2-proxy ne corrige. Atteignabilité mesurée par `govulncheck` v1.11.0 (`golang.org/x/vuln`, dernière version, 2026-12-10, aucun
avis OSV ; image `golang:1.27.5-trixie@sha256:0927a69e…`, conteneur jetable, cache sur disque, `-mode=binary` sur `/bin/oauth2-proxy`) :
3 exposées (déni de service), 2 non atteignables, 1 peu probable ; détail et condition de levée : **EXT-72** de `FINDINGS.md`.

## Passe finale, lot 6 — correctifs de sécurité (2026-12-21, D-085)

Branche `final/6-securite`. Versions et condensats vérifiés à la source le 2026-12-21. Retour arrière :
`docker-compose.rollback-final6.yml`. Licences inchangées (lxml BSD-3-Clause, starlette BSD-3-Clause, les autres MIT ou Apache-2.0).

| Composant | Avant | Après | Motif |
|---|---|---|---|
| starlette (`app`) | 1.7.0 | **1.11.2** | CVE-2026-155725 (HIGH), trois avis MEDIUM ou LOW |
| urllib3 (`app`, analyseur) | 2.8.0 | **2.8.1** | CVE-2026-141412, -141413, -141414 (HIGH) |
| lxml (`app`) | 6.1.3 | **6.2.1** | GHSA-23p9-v872-36p9, -59qx-3jjv-x996, -27mw-m39x-fm32 ; correctifs de libxml2 embarqués |
| python-multipart (`app`) | 0.0.32 | **0.0.37** | GHSA-qj86-fwff-p8c8 (MEDIUM), GHSA-2mhv-3mch-9wvq |
| pydantic, pydantic_core (`app`, analyseur) | 2.13.5, 2.46.5 | **2.14.4, 2.50.5** | Cinq avis MEDIUM (contournements de validation) |
| PyYAML (`app`, analyseur) | 6.0.3 | **6.0.5** | CVE-2026-142207 |
| websockets (`app`) | 17.2 | **17.4** | GHSA-6m5v-9gmr-5665 (MEDIUM) |
| typing-inspection | 0.4.4 | 0.4.5 | Exigée par pydantic 2.14 |
| `python:3.14.11-slim` | `03d49e06…` | **`f184ac05…`** | Paquets Debian à jour (CVE-2026-150246) ; même Python |
| `docker-socket-proxy:3.4` | `0467aabf…` | **`c515059c…`** | busybox (EXT-73) |
| Keycloak (**laboratoire**) | 26.8.3 | **26.8.4** | Nombreux avis de sécurité |
| certifi, Firefox stable (**outils de test**) | 2026.7.22 ; 162.0.1 | **2026.11.20 ; 162.0.2** | CVE-2026-144304 (CRITICAL, certifi) |

Non montés : FastAPI (EXT-87, montée au lot 7, voir plus bas), PyMuPDF 2.3, Presidio 2.2.366, Traefik (même contenu), Playwright 1.63.0 (outil de test, sans réseau
ou contre le seul laboratoire).

### État des vulnérabilités au 2026-12-21 (HIGH et CRITICAL)

trivy 0.77.0, base du jour, `govulncheck` 1.11.0, avis des projets (`tools/dependencies/advisories.py`).

| Image | Livrée | Corrigeables | Sans correctif de l'amont |
|---|---|---|---|
| `app` | Oui | 0 selon trivy ; FastAPI (EXT-87, atténuée) | 85 (39 identifiants, paquets Debian) |
| Analyseur | Oui | 0 | 51 (Debian) |
| Traefik v3.7.23 | Oui | 3 selon trivy, aucune image publiée ne les corrige (EXT-73) | 0 |
| oauth2-proxy v7.15.6 | Oui | 5 selon trivy, aucune version publiée ne les corrige (EXT-72) | 0 |
| docker-socket-proxy, busybox | Oui | 0 | 0 |
| Keycloak 26.8.4 | **Non, laboratoire** | 0 | 3 |

**Justification des vulnérabilités sans correctif Debian** (`app` et analyseur ; état « affected » ou « fix_deferred ») :

| Paquets | Pourquoi elles ne sont pas atteignables |
|---|---|
| libxml2 (dont la seule CRITICAL, CVE-2026-6653) | Bibliothèque du système, chargée par `libarchive` (dépendance de Tesseract) ; les DOCX sont lus par la copie de lxml, à jour |
| tesseract | Fichiers de modèle (`.traineddata`) piégés : les nôtres viennent de Debian, en lecture seule ; l'utilisateur n'en fournit jamais |
| libtiff6 | Fonction d'un outil en ligne de commande (`process_command_opts`) ; TIFF refusé au dépôt |
| libcurl, krb5 | Clients réseau jamais appelés ; conteneurs sans accès à Internet |
| libexpat, libx11, libxrender | Dépendances graphiques de l'OCR et des polices ; ni XML de l'utilisateur, ni serveur X |
| sqlite | Recherche plein texte et commande `.recover` : aucune base SQLite utilisée |
| util-linux, mount, systemd, dpkg, acl, ncurses, perl | Outils jamais lancés ; élévation locale sans objet : utilisateur non privilégié, `no-new-privileges`, aucune capacité, système de fichiers en lecture seule, seccomp |

**anyio** (GHSA-g36m-r6gw-cj73, HIGH, sans correctif) : ne concerne que `run_process` et `open_process`, que l'application n'appelle pas.
**Condition de levée** pour toutes : correctif publié par l'amont, à reprendre à la veille mensuelle.

**Sous HIGH, signalées par les avis des projets** (passage complet du 2026-12-21) : Pillow 13.0.0, GHSA-rr9w-vmjp-9cg9 (LOW,
corrigée en 13.1.0, `ImageMath` jamais appelé : backlog, montée à la veille mensuelle). lxml GHSA-23p9-v872-36p9 et starlette
GHSA-v5gw-mw7f-84px : faux positifs de l'outil (plage déclarée sans borne haute, version corrigée antérieure à la nôtre), corrigé
dans `advisories.py`. Limite : sans jeton, l'API de GitHub accepte 60 requêtes par heure, un passage complet par heure au plus.


## Passe finale, lot 7 — FastAPI 0.163.2 et `opentelemetry-api` (2026-12-22, D-086)

Accord humain du 2026-12-22 (nouvelle dépendance de production), sous conditions. Sources interrogées le 2026-12-22 : API JSON de PyPI,
GitHub (dépôts et avis du projet), OSV.

| Paquet | Image | Avant | Retenue | Dernière stable observée | Audit | Licence | Remarque |
|---|---|---|---|---|---|---|---|
| fastapi | `app` | 0.141.1 | **0.163.2** (2026-11-17) | 0.168.4 (2026-12-21) | GHSA-f56c-v883-vx8r (CVE-2026-155328, HIGH) corrigée en 0.163.2 ; OSV : aucune sur 0.163.2 | MIT | Première version corrigée ; plus récente sans motif de sécurité (D-084 point 7) ; dépôt actif (dernier commit le 2026-12-21), non archivé |
| opentelemetry-api | `app` | — | **1.46.2** (2026-12-17) | 1.46.2 | OSV : aucune | Apache-2.0 (compatible AGPL-3.0) | **Nouvelle**, imposée par FastAPI ≥ 0.163 (`opentelemetry-api>=1.44.0`). Dépend de `typing_extensions` seul, déjà présent. Projet OpenTelemetry (CNCF), versions toutes les deux à six semaines, dépôt actif (2026-12-22), non archivé |

**Contrôles** (observé) :
- verrou de `app` régénéré par la méthode de `maintenance-dependances.md` §4 : seuls `fastapi` change et `opentelemetry-api` s'ajoute,
  avec empreinte ; empreinte de la roue `opentelemetry-api` identique à celle de PyPI, roue FastAPI vérifiée par `sha256sum -c` ;
- **ni SDK ni exportateur** : la seule distribution `opentelemetry*` installée est `opentelemetry-api` (test
  `test_fastapi_corrige_et_telemetrie_coupee`) ; FastAPI n'importe le SDK et les exportateurs OTLP que si
  `FASTAPI_OTEL_AUTO_CONFIGURE=true` **et** `OTEL_SDK_DISABLED` différent de `true` (lu dans `fastapi/telemetry/_runtime.py`) ;
- `OTEL_SDK_DISABLED=true` dans l'image (`app/Dockerfile`) ; télémétrie propre à FastAPI coupée dans le code (`telemetry=` de
  `FastAPI()`, `main.py`) ;
- **aucune connexion sortante** (observé, 2026-12-22) : capture `tcpdump` dans l'espace réseau du conteneur `app` (SYN sans ACK et
  UDP), pendant les bancs d'accès à l'audit, de l'API documents, du parcours web et des événements, puis au redémarrage d'`app` ;
  destinations : l'analyseur (`presidio-analyzer:3000`, 32 SYN) et le DNS interne de Docker (64 requêtes, toutes pour
  `presidio-analyzer`) ; aucune vers `localhost:4318`, ni vers l'extérieur. Les premières millisecondes du démarrage échappent à la
  capture ; la lecture de `_runtime.py` et le test couvrent ce moment ;
- `app` sous le profil seccomp en mode audit pendant ces bancs : aucun appel système audité ;
- bancs identiques (clôture `lot7b`) : corpus 0,983, secrets 21/21, 16 zones sans perte, `tokens` 60/60, API documents 51/51 ;
- trivy (base du 2026-12-21) : image `app` **0 HIGH ou CRITICAL corrigeable**, 85 sans correctif Debian, comme au lot 6 ;
- suite serveur : un avertissement de plus, `DeprecationWarning` de `opentelemetry._logs` importé par FastAPI, sans effet.

### État des vulnérabilités au 2026-12-22 (HIGH et CRITICAL)

trivy 0.77.0, base du 2026-12-21 à 19 h 15 (la plus récente publiée au moment du contrôle), le 2026-12-22, sur **toutes les images en
service** et busybox (déclarée dans `docker-compose.yml`), désignées par leur empreinte. `govulncheck` et avis des projets : contrôle du
2026-12-21, sans changement d'image Go depuis. Dernières versions publiées vérifiées le 2026-12-22 : Traefik v3.8.3 et v3.7.23
(2026-12-17), oauth2-proxy v7.15.6 (2026-11-05).

| Image | Livrée | Corrigeables | Sans correctif de l'amont |
|---|---|---|---|
| `app` 0.2.0-dev (`45110e5c…`) | Oui | **0** (FastAPI 0.163.2 : EXT-87 corrigée) | 85 (paquets Debian) |
| Analyseur 0.2.0-dev (`14e79ac2…`) | Oui | 0 | 51 (paquets Debian) |
| Traefik v3.7.23 (`a403779c…`) | Oui | 3 selon trivy (busybox, CVE-2026-124747), aucune image publiée ne les corrige (EXT-73) | 0 |
| oauth2-proxy v7.15.6 (`c3415e86…`) | Oui | 5 selon trivy (Go 1.26.10, `x/net`), aucune version publiée ne les corrige (EXT-72) | 0 |
| docker-socket-proxy 3.4 (`c515059c…`) | Oui | 0 | 0 |
| busybox 1.38.0 (`fd7dc986…`) | Oui | 0 | 0 |
| Keycloak 26.8.4 (`787cf57b…`) | **Non, laboratoire** | 0 | 3 (OpenJDK, sqlite) |

Identique au 2026-12-21, sauf FastAPI. Justifications des vulnérabilités sans correctif : celles du tableau du 2026-12-21.
