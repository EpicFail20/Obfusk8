# Compte rendu — phase « Documents dans l'extension » (serveur)

Décisions : D-068 (serveur), D-023 (extension). Branches locales `feat/documents-api` (depuis `feat/text-api`, 2e63f5d) et
`feat/documents` de l'extension (depuis `main`, 9cc736e). Rien n'est poussé. Compte rendu de l'extension :
`docs/phase-documents-report.md` du dépôt `obfusk8-extension`.

## 1. Ce qui change (lot a)

- **`app/documents_api.py`** (nouveau module, `mypy --strict`) : routes `/api/v1/documents` (dépôt, révision, aperçus de page,
  images DOCX, finalisation, résultat, aperçu du résultat, suppression), contrat FR/EN `docs/api-extension.md` §2.4.
- **Même moteur que l'interface web** : le module appelle les fonctions du flux web, il ne les recopie pas.
  `main._detect_document_sync` reçoit `job_id` et `render=False` ; les quatre gestionnaires (`pdf`, `image`, `docx`, `csv`) rangent dans
  le travail ses **données de révision** (`review` : les mêmes regroupements que la page de révision, rectangles en unités de page) et
  ne construisent la page HTML que pour le web. `main._finalize_document_sync` reçoit `channel="extension"` (audit) et rend alors le
  fichier produit au lieu d'une réponse. Quotas, fil documents, antivirus, plafonds, audit : inchangés et communs.
- **Accès** : jeton toujours exigé (401 sinon, cookie refusé), `Origin` de l'extension sur `POST`/`DELETE`, identité `sub`.
  Travail d'un autre utilisateur = 404 identique à « inconnu ». Corps de finalisation JSON strict (128 Kio), entrée malformée refusée.
- **Résultat** : déplacé dans `WORKDIR/extension/`, hors de portée de `/api/download/{job_id}` (sans contrôle de propriétaire, audit
  1.18), servi à son seul propriétaire, **effacé au premier téléchargement complet**, sinon par `DELETE` ou au bout de
  `FILE_TTL_SECONDS` (balayage étendu au sous-répertoire).
- **Traefik** : routeurs `app-docs-upload` et `app-docs` (débit par utilisateur, plafonds de corps égaux à ceux de l'application) ;
  drapeau `ENABLE_DOCUMENTS_API` (désactivé par défaut) dans `docker-compose.yml` et les deux `env.*.example` (accord D-068 point 7).
- **Bancs** : `benchmarks/e2e/e2e_documents_api.py` (chaîne complète, vrais jetons), `benchmarks/e2e/check_final_document.py`
  (contenu des fichiers finaux téléchargés par l'extension).

Commits : D-068 ; API documents (238b4a2) ; routeurs Traefik et drapeau (4509f4c) ; banc et constats (0050141) ; documentation et
compte rendu. Le test d'alignement des routeurs (238b4a2) ne passe qu'avec le commit suivant (4509f4c) : écart d'ordre, sans effet
sur la branche finale.

## 2. Résultats (observé)

| Contrôle | Résultat |
|---|---|
| `app/run-tests.sh` (seccomp `app-enforce.json`) | **863 passés** (817 existants sans modification + 46 nouveaux) |
| Couverture de `documents_api.py` (hors seccomp) | 94 % (367 instructions, 13 non couvertes) |
| `ruff`, `mypy --strict`, `bandit` (module et tests) | aucun constat |
| Bout en bout, interface web (`e2e_document_flow`, 8 cas) | 8/8, `exposed=0` partout |
| Zones des documents (`doc_zones_snapshot --compare`, réf. 2026-12-18T152231) | 16 combinaisons : 0 perdue, 0 étendue, 0 ajoutée |
| API texte (`e2e_text_api`) ; jetons (`e2e_extension_oidc tokens`) | 34/34 ; 0 échec |
| API documents (`e2e_documents_api flow`, chaîne complète) | 20 vérifications, 0 échec (dont **même fichier final que le web** : texte et rendu identiques, empreinte `4eec9699c5d01efa`) |
| Extension, `e2e-lab` sur la pile (dont le nouveau parcours Documents) | 4/4 |
| Fichiers finaux téléchargés par l'extension (`check_final_document.py`) | 0 échec : nom et zone dessinée non extractibles, texte gardé présent, métadonnées vides, image DOCX noire |
| Journaux et audit : contenu soumis ; fragments de jeton | 0 trouvé (633 valeurs) ; 0 trouvé |
| Ports | 80 et 443 sur `192.168.1.35` seulement |
| Garde-fous de détection : secrets | 21/21 (sans thème, `it`, `medical`) |
| Garde-fous de détection : corpus principal | **0,983** sous chaque thème (garde-fou 0,953), 17 valeurs exposées ; résultats identiques à la référence de la maintenance (`quality-20261218T150224`) hors métadonnées |

### 2.1 Garde-fous de détection

Aucune règle de détection ne change dans cette phase (D-067) : `benchmarks/results/quality-20261218T230536` est identique à
`quality-20261218T150224` hors métadonnées (masquage 0,983, 17 valeurs exposées, sous chacun des quatre thèmes) ;
`secrets-20261218T224719` : 21/21 sous chaque thème, 0 faux positif sur 30 textes ordinaires.
`latency-20261218T231127` : prompt de 2 000 caractères p95 76,2 ms (74,2 à 78,7 ms aux lots de la maintenance) ; zones des
documents : `doc-zones-20261218T224341`, identiques à `doc-zones-20261218T152231`.

### 2.2 Délais d'attente (D-068 point 3)

- **Traefik 3.7** (documentation officielle, valeurs par défaut, non modifiées) : `readTimeout` 60 s borne la **lecture de la
  requête**, corps compris (25 Mo sur le réseau local : bien en dessous) ; `writeTimeout` 0 et `responseHeaderTimeout` 0 : **aucune
  limite** sur l'attente de la réponse. Observé : une requête de plus de 10 min (EXT-75) est restée ouverte à travers Traefik jusqu'à
  l'abandon du client.
- **Serveur** : détection bornée par `MAX_DETECTION_SECONDS` (90 s), plus l'attente du fil documents unique.
- **Client** (extension) : `DOCUMENT_TIMEOUT_MS` = **300 s** ; au-delà, le travail est laissé à l'échéance du serveur (15 min).
- **Mesuré au laboratoire** : photographie A4 à 400 dpi (OCR, 484 zones) **7,2 s** ; PDF de 20 pages numérisées 0,7 s (sans OCR :
  EXT-74) ; PDF texte dense de 10 pages 19 s (profil hors pile) ; PDF texte dense de 70 pages **plus de 10 min** (EXT-75).

## 3. Observé et supposé

**Observé** : tout le §2 ; parité web/API sur le PDF du banc (texte et rendu des pages identiques) ; isolement entre comptes à travers
la chaîne (404) ; plafond de 128 Kio appliqué par Traefik (413) ; effacement au premier téléchargement (404 au second).

**Supposé, non mesuré** :
- Parité web/API pour DOCX, CSV et image : par construction (mêmes fonctions), vérifiée par les tests unitaires et le banc
  (zones, fichiers finaux), pas par une comparaison octet pour octet de fichiers finaux de ces formats.
- Un client hors navigateur forge `Origin` : la règle protège la session de l'agent contre les autres extensions, ce n'est pas une
  authentification (comme pour l'API texte, §8.1).
- Le registre des résultats est en mémoire : après un redémarrage d'`app`, un résultat non téléchargé n'est plus servi (404) et
  reste sur disque jusqu'au balayage (`FILE_TTL_SECONDS`).

## 4. Constats hors périmètre (`FINDINGS.md`)

- **EXT-74** (élevée) : un **PDF numérisé** ne passe pas par l'OCR (aucune zone, sans avertissement), dans les deux accès.
- **EXT-75** (élevée) : un **PDF texte long et dense** occupe le fil documents plus de 10 min (localisation et regroupement hors
  échéance), préexistant (mêmes durées avec l'image d'avant la phase).

## 5. Revue sécurité

**Vérifié** : jeton exigé sur toutes les routes (cookie refusé, tests et chaîne) ; identifiants imprévisibles **et** contrôle du
propriétaire (révision, aperçus, images, finalisation, résultat, aperçu du résultat, suppression ; 404 indiscernable) ; résultat hors
de `/api/download` ; quotas communs ; taille, type, antivirus du flux web ; corps strict et plafonné deux fois ; images DOCX servies
seulement en PNG, JPEG, GIF, BMP (pas de SVG) ; réponses `no-store`, `nosniff`, `CSP default-src 'none'` ; journaux et audit sans
contenu ni nom de fichier (test et chaîne) ; conservation raccourcie (premier téléchargement) ; `strip-authorization` absent des deux
routeurs (le jeton est l'authentification), présent sur toutes les routes web.

**Modèle de menace (résumé)** : entrée géante (plafonds Traefik et application, `MAX_UPLOAD_MB`) ; Unicode piégeux (champs du formulaire
et du corps validés, noms de fichier seulement hachés) ; concurrence (fil documents unique, quotas) ; déni de service (débit par
utilisateur ; **EXT-75** reste ouvert) ; énumération (identifiants de 128 bits, 404 uniforme).

**Points ouverts** : EXT-74, EXT-75. **À différer au pentest** : contournement du contrôle de propriétaire par course entre
finalisation et téléchargement ; fichiers piégés (PDF, DOCX) par l'API comme par le web ; épuisement du fil documents par un
utilisateur authentifié.

## 6. Procédure de test manuel

1. Serveur : `cd ~/obfusk8 && git switch feat/documents-api`, `ENABLE_DOCUMENTS_API=true` dans `.env` (avec `ENABLE_EXTENSION_API`
   et `ENABLE_EXTENSION_OIDC` déjà à `true`), puis
   `docker compose -f docker-compose.yml -f docker-compose.build.yml build app && docker compose up -d app`.
2. Extension : `cd ~/obfusk8-extension && git switch feat/documents`, `tools/run.sh build-lab oidc`, copier `dist/lab-oidc` dans
   `~/obfusk8-ext-lab`, recharger l'extension dans `chrome://extensions`.
3. Panneau → **Se connecter** → **Caviarder un document** : l'onglet Documents s'ouvre (aucun onglet obfusk8).
4. PDF synthétique (par exemple un compte rendu fictif avec un nom, une date, un téléphone) : **Analyser le document**, décocher une
   zone (ses occurrences suivent), **Ajouter une zone à masquer** et tracer un rectangle sur un passage non détecté, **Générer**,
   vérifier l'aperçu, **Télécharger** : ouvrir le fichier `caviarde_…`, sélectionner le texte sous les zones (rien ne doit venir).
5. DOCX synthétique avec une image : cocher l'image, générer, télécharger, vérifier le carré noir.
6. Effacements : pendant une analyse, **Tout effacer et se déconnecter** (le document ne s'affiche pas) ; pendant une révision,
   verrouiller le poste (l'onglet se vide, message) ; **Nouveau prompt** dans le panneau ne touche pas à l'onglet.
7. Second compte : il ne voit jamais le document du premier (identifiant copié depuis les journaux de Traefik : 404).

## 7. Écarts consignés

- La règle de report nommée « D-066 » dans le prompt est D-067 (D-066 : choix de la maintenance).
- Branches de maintenance et `feat/ext46` encore présentes en local (non supprimées : l'humain s'en charge).
- D-018 prévoyait « ajout d'un terme à masquer » : au backlog (D-068 point 6).
- L'événement d'audit de finalisation du web n'a pas de clé `event` (format existant conservé) ; celui de l'extension non plus,
  avec `channel`.

## 8. Décisions qui vous reviennent

1. **EXT-74** (PDF numérisé sans OCR) et **EXT-75** (PDF long et dense) : lot de correction, ou acceptation documentée.
2. Activation de `ENABLE_DOCUMENTS_API` au pilote.
3. Diff proposé de `CLAUDE.md` (ci-dessous), à relire avant application.

```diff
 **Plafonds en double** : …
+**API documents de l'extension** (D-068) : `app/documents_api.py`, drapeau `ENABLE_DOCUMENTS_API` (exige `ENABLE_EXTENSION_API` et
+`ENABLE_EXTENSION_OIDC`), jeton toujours exigé. Elle appelle les fonctions du flux web (`_detect_document_sync(render=False)`, données
+de révision `review` rangées par les gestionnaires, `_finalize_document_sync(channel="extension")`) : toute modification du flux
+documents vaut pour les deux accès et se vérifie sur les deux (`e2e_document_flow.py`, `e2e_documents_api.py`). Résultats dans
+`WORKDIR/extension/`, hors de portée de `/api/download`, effacés au premier téléchargement. Routeurs `app-docs-upload` et `app-docs`.
```
