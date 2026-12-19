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

Mise à jour le 2026-12-19 (D-069) : étapes 8 à 13.

1. Serveur : `cd ~/obfusk8 && git switch feat/documents-api`, `ENABLE_DOCUMENTS_API=true` dans `.env` (avec `ENABLE_EXTENSION_API`
   et `ENABLE_EXTENSION_OIDC` déjà à `true`), puis
   `docker compose -f docker-compose.yml -f docker-compose.build.yml build app && docker compose up -d app`.
   Vérifier les seuils en service : `docker compose exec -T app sh -c 'echo $MAX_PDF_ANALYSIS_CHARS $PDF_OCR_PAGE_COST_CHARS'`
   doit afficher `45000 4500`.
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
8. **Fichiers synthétiques de D-069** : depuis `~/obfusk8`,
   `mkdir -p ~/obfusk8-test-manuel && docker run --rm --network none -u "$(id -u)" -v ~/obfusk8-test-manuel:/out -v "$PWD:/repo:ro" -w /repo --entrypoint python ghcr.io/epicfail20/obfusk8-app:0.2.0-dev benchmarks/e2e/make_manual_test_files.py /out`
   (quatre PDF ; nom fictif « Camille Martin »).
9. **PDF numérisé** (`1-numerise-2-pages.pdf`), dans l'onglet Documents **et** dans l'interface web : avertissement « Document
   numérisé (pages 1–2) : texte lu par reconnaissance optique, moins fiable ; l'écriture manuscrite n'est pas lue… » (D-070) ; une zone sur chaque « Camille Martin » ; générer,
   télécharger, ouvrir le fichier : **aucun texte sélectionnable**, les noms sous des rectangles noirs, le reste lisible.
10. **Photo enregistrée en PDF** (`2-photo-enregistree-en-pdf.pdf`) : même avertissement (page 1) ; vérifier que le nom est couvert ;
    sinon tracer une zone à la main (c'est le rôle de l'avertissement), générer, contrôler le fichier.
11. **PDF « avec recherche »** (`3-avec-recherche-calque-decale.pdf`, calque de texte invisible décalé de 40 points sous l'image) :
    avertissement de page numérisée ; la zone est placée **sur le nom visible**, pas sur le calque ; dans le fichier final, aucun
    texte sélectionnable (le calque a disparu).
12. **PDF trop long** (`4-trop-long-11-pages-numerisees.pdf`) : refus immédiat, dans les deux accès, « Document trop long pour être
    analysé dans le délai imparti : coût estimé 49500 caractères, plafond 45000 (une page numérisée compte pour 4500 caractères, soit
    10 pages numérisées au plus). Découpez-le en plusieurs documents plus courts et traitez-les l'un après l'autre. » (D-070).
13. **Téléchargement par un autre utilisateur** (EXT-76) : compte 1 dans l'interface web, caviarder un PDF jusqu'à la page de
    résultat, copier l'adresse du lien **Télécharger** (`https://obfusk8.lab.local/api/download/<identifiant>`) ; dans une fenêtre de
    navigation privée connectée avec le compte 2, ouvrir cette adresse : « Fichier introuvable ou déjà purgé » (404) ; le compte 1
    télécharge toujours son fichier.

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

## 9. Compte rendu complémentaire — décisions du 2026-12-19 (D-069)

Commits sur `feat/documents-api` : EXT-76 (d334916) ; EXT-74 et EXT-75 (f1105be) ; bancs, documentation, `CLAUDE.md` (commit suivant).
Extension (`feat/documents`) : avertissements de l'onglet (39f7a79), puis bout en bout et documentation (D-024).

### 9.1 Ce qui change

- **EXT-74, pages numérisées** (`app/pdf_pages.py`, `main._handle_detect_pdf`, commun aux deux accès) : chaque page est classée avant
  l'analyse. Elle est lue **comme une image** quand elle a moins de 20 lettres ou chiffres extraits, ou quand des images couvrent 50 %
  ou plus de sa surface (scan, photo, PDF « avec recherche »). Rendu à 300 dpi en niveaux de gris, OCR existant sans agrandissement,
  même analyse ; les noms confirmés se propagent vers et depuis ces pages. À la finalisation, la page est rendue en couleur, ses zones
  (détectées gardées et manuelles) peintes en noir, puis **tout son contenu est effacé** (texte, images, dessins, annotations, champs,
  liens) et remplacé par cette seule image JPEG ; une page tournée est reconstruite droite. Avertissements FR/EN dans la page de
  révision web et l'onglet Documents ; champs `scanned_pages` et `unanalyzed_image_pages` de l'API ; audit : `ocr_pages`,
  `unanalyzed_image_pages` (nombres, seulement s'ils sont non nuls).
- **Fermeture** : un échec ou une expiration de l'OCR sur une page refuse le document (400) avec un message qui nomme la page ; la place
  du quota est rendue.
- **EXT-75, coût d'entrée** : refus avant toute analyse au-delà de `MAX_PDF_ANALYSIS_CHARS` (45 000), une page lue par OCR comptant
  `PDF_OCR_PAGE_COST_CHARS` (4 500) ; variables dans `docker-compose.yml` et les deux `env.*.example`.
- **EXT-76** : `/api/download` contrôle le propriétaire (§9.2).
- **Refactorisation sans changement de comportement** : la passe 2 de `_detect_pdf` sur une page texte est sortie dans
  `_propagated_rects_on_text_page` (corps déplacé tel quel), pour ne pas faire grossir une fonction déjà au-delà des seuils de ruff.

### 9.2 Résultats (observé)

| Contrôle | Résultat |
|---|---|
| `app/run-tests.sh` (seccomp `app-enforce.json`, image déployée) | **894 passés** (863 avant ; 26 cas dans `test_pdf_pages.py`, 5 dans `test_download_owner.py`) |
| Couverture (hors seccomp) | `pdf_pages.py` 99 % (86 instructions, 0 manquante, 1 branche partielle) ; fonctions nouvelles de `main.py` : 96 % des lignes |
| `ruff`, `mypy --strict`, `bandit` | nouveaux fichiers : aucun constat (bandit : `assert` des tests seulement) ; `main.py` : 76 constats ruff contre 77 avant, bandit inchangé (3 `md5` existants) |
| Interface web, 8 cas (`e2e_document_flow`) | 8/8, `exposed=0` ; téléchargements web en 200 avec le contrôle de propriétaire |
| Zones des documents (`doc_zones_snapshot`, réf. `doc-zones-20261218T224341`) | **identiques** (16 combinaisons, `doc-zones-20261219T095800`) |
| API documents (`e2e_documents_api flow`, chaîne complète, vrais jetons) | **27 vérifications, 0 échec**, dont PDF numérisé et PDF « avec recherche » au calque décalé propres sur le fichier final, refus pour longueur identique dans les deux accès, EXT-76 (autre compte 404), parité web/API inchangée (`4eec9699c5d01efa`) |
| API texte ; jetons ; connexions | 34/34 ; 0 échec ; comptes 1 à 3 OK (compte 4 KO, EXT-63) ; seccomp mode 2 |
| Journaux | 633 valeurs cherchées, 0 trouvée ; 0 fragment de jeton ; ports sur 192.168.1.35 seulement |
| **Corpus principal** (garde-fou 0,953) | **0,983** sous chaque thème, 17 exposées, **résultats identiques** à `quality-20261218T230536` (`quality-20261219T102139`) |
| **Secrets** | **21/21** sous chaque thème, 0 faux (`secrets-20261219T100322`) |
| Latence, prompt de 2 000 caractères | p95 **75,5 ms** (76,2 avant) (`latency-20261219T102730`) |

**Durées mesurées** (pile du laboratoire, 1 CPU pour `app`, chaîne complète sauf mention) :

| Document | Coût estimé | Réponse |
|---|---|---|
| 1 page numérisée (30 lignes, A4) | 4 500 | 201 en 2,4 s, 60 zones |
| 5 pages numérisées | 22 500 | 201 en 12,2 s, 300 zones |
| 10 pages numérisées | 45 000 (plafond) | 201 en 24,5 à 25,0 s, 600 zones (**0 avant D-069**) |
| 11 pages numérisées | 49 500 | **400 immédiat** |
| OCR seul d'une page dense de 55 lignes (conteneur jetable, 1 CPU) | — | 5,45 à 5,88 s, 55 noms sur 55 lus |
| PDF texte dense, 10 pages (28 305 caractères) | 28 305 | 201 en 21,5 s |
| 15 pages (42 660) | 42 660 | 201 en 49,6 à 50,1 s |
| 16 pages (45 531) | 45 531 | **400 immédiat** |
| 20 pages (57 015) ; 25 pages (71 370), mesurés avant le plafond | — | 76,7 s ; 118,2 s |

**Seuils retenus** : `MAX_PDF_ANALYSIS_CHARS` = 45 000 garde le pire cas mesuré (PDF dense, un nom et un téléphone par ligne) vers
55 s, sous `MAX_DETECTION_SECONDS` (90 s) et loin du délai du client (300 s). `PDF_OCR_PAGE_COST_CHARS` = 4 500 : la page numérisée
dense (5,6 s) au débit mesuré au plafond (environ 820 caractères par seconde) ; soit **10 pages numérisées au plus** par PDF.

### 9.3 Observé et supposé

**Observé** : tout ce qui précède. Avant correctif, la route `/api/download` ne recevait même pas l'identité de l'appelant
(`download() takes 1 positional argument`, test écrit avant le correctif) ; pour un PDF « avec recherche » au calque aligné, le chemin
texte noircit déjà les pixels sous la zone (min = max = 0, test conservé) ; avec un bruit « sel et poivre » sur 1 % des pixels d'une
fausse photo, l'OCR lit « Camille Marti a » (aucune zone sur le nom : le cas de l'avertissement).

**Supposé, non mesuré** :
- Les vrais scans de l'établissement (qualité, résolution, écriture manuscrite) : seuls des documents synthétiques ont été lus. Une
  écriture manuscrite n'est pas lue par Tesseract ; la page est quand même reconstruite en image, sans zone.
- Le coût d'une page numérisée varie avec sa densité : 4 500 couvre la page dense mesurée, pas une page plus dense ; la limite de
  temps réelle reste à faire (D-045 point 29).
- Un PDF de plus de 10 pages numérisées est refusé : contrainte forte pour des dossiers scannés ; à revoir avec la limite de temps
  réelle et l'analyse en arrière-plan (backlog).
- Les pages lues par OCR perdent leur texte sélectionnable dans le fichier final (choix de sûreté) ; une page texte qui porte une
  grande photo (50 % ou plus) aussi.
- Le registre des propriétaires d'EXT-76 est en mémoire : un redémarrage de `app` rend les résultats web restants introuvables jusqu'à
  leur purge (fermeture voulue).

### 9.4 Revue sécurité

- **Vérifié** : aucune page lue par OCR n'est rendue sans traitement (décision rangée dans le travail, appliquée telle quelle ; test du
  calque décalé, des annotations, liens et champs) ; aucun contenu dans les journaux (le seul journal ajouté donne des nombres ; test
  d'audit ; banc des journaux 0/633) ; rendu borné par `MAX_IMAGE_PIXELS` et `_check_page_images_sane` avant tout rendu ; OCR borné par
  `MAX_OCR_SECONDS` par page et par l'échéance de détection entre les pages ; refus d'entrée avant tout rendu ; EXT-76 : même réponse
  qu'un identifiant inconnu, rendue avant la recherche du fichier ; aucun appel système nouveau (OCR déjà utilisé par le flux images,
  suite sous seccomp).
- **Ouvert** : images insérées des pages texte (D-045 point 28) ; limite de temps réelle (D-045 point 29) ; mémoire d'une page A3 à
  300 dpi en couleur (environ 52 Mo de pixels, puis JPEG) sous le plafond de 1 Go, non mesurée.
- **À différer au pentest** : PDF construits pour tromper le classement (texte invisible en dehors d'une image, image découpée en
  tuiles de moins de 50 %, texte en couleur du fond), bombes de décompression dans une page numérisée, course entre finalisation et
  téléchargement d'un autre compte.

### 9.5 Écarts consignés

- **PDF « avec recherche »** : la décision demandait le traitement image seulement si les pixels n'étaient pas noircis. Ils le sont
  quand le calque est aligné (mesuré), mais ces pages passent **toujours** par le traitement image : le calque d'un scanner peut être
  décalé ou mal reconnu, et la zone tomberait alors à côté du nom (test du calque décalé). Plus strict ; à confirmer (D-069 point 1).
- **Seuils dans `docker-compose.yml`** : deux lignes ajoutées pour les rendre réglables, en application de « seuils documentés et
  réglables » (D-069 point 2) ; à confirmer au titre de `CLAUDE.md` §9.
- **Tests existants modifiés** (`CLAUDE.md` §4) : deux tests de `test_main_units.py` et un de `test_documents_api.py` appelaient
  `main.download(job_id)` sans identité, sur un fichier sans propriétaire, exactement le cas que corrige EXT-76 ; ils enregistrent
  maintenant le propriétaire et passent son identité (le premier vérifie toujours les en-têtes de cadrage, le second l'absence de
  relâchement, le troisième que le résultat de l'extension reste hors de portée de la route web).
- **Message du commit f1105be** : il annonce « 31 tests » ; le fichier en compte 26 cas (24 fonctions, dont 2 paramétrées). Non
  corrigé (pas de réécriture d'historique sans accord).
- Le `main` distant du serveur porte deux commits faits sur GitHub (« Update LICENSE », « Add files via upload ») absents des branches
  de travail : une fusion en avance rapide de `main` est impossible ; elle n'est pas demandée ici. Le changement de `LICENSE` est à
  vérifier (licence AGPL-3.0 attendue, `CLAUDE.md` §6).

### 9.6 Fusions (commandes à lancer vous-même, dans l'ordre)

`feat/ext46` et `feat/maintenance-2026-12` sont déjà dans `origin/feat/text-api` (2e63f5d) ; `feat/documents-api` en descend
(en avance rapide). Côté extension, `origin/main` (9cc736e) contient `feat/nouveau-travail` et `chore/maintenance-2026-12` ;
`feat/documents` en descend (en avance rapide).

**Serveur** :
```
cd ~/obfusk8
git fetch origin
git switch feat/text-api
git merge --ff-only origin/feat/text-api
git merge --ff-only feat/documents-api
git push origin feat/text-api
```
**Extension** :
```
cd ~/obfusk8-extension
git fetch origin
git switch main
git merge --ff-only origin/main
git merge --ff-only feat/documents
git push origin main
```
**Branches locales à supprimer après la fusion** (`git branch -d` refuse une branche non fusionnée) :
- serveur : `git branch -d feat/ext46 feat/maintenance-2026-12 feat/documents-api` ; anciennes branches déjà contenues, sans
  distant : `feat/durcissement feat/option2-serveur feat/pilote-serveur` ;
- extension : `git branch -d feat/nouveau-travail chore/maintenance-2026-12 feat/documents feat/option2` ; `feat/ajustements` et
  `feat/prototype` existent aussi sur le distant (à supprimer des deux côtés si vous le souhaitez).

### 9.7 Décisions qui vous reviennent

1. PDF « avec recherche » toujours lus par leurs pixels (§9.5) : confirmer.
2. Seuils de 45 000 et 4 500 (10 pages numérisées au plus) : confirmer, ou relever en acceptant un pire cas plus long que 55 s.
3. Les deux lignes de seuils dans `docker-compose.yml` : confirmer.
4. Commits de `LICENSE` sur le `main` distant du serveur : à examiner avant toute fusion vers `main`.

## 10. Complément — décisions du 2026-12-19 (D-070)

- Message de refus d'un PDF trop long : il donne le nombre de pages numérisées admises (`MAX_PDF_ANALYSIS_CHARS //
  PDF_OCR_PAGE_COST_CHARS`, 10, division protégée contre un réglage à 0) et propose de découper le document ; avertissement des pages
  numérisées : « l'écriture manuscrite n'est pas lue » (FR/EN, interface web et onglet Documents). Tests écrits d'abord (2 échecs,
  puis 0). Relèvement des seuils : backlog (dépend d'EXT-75).
- **Observé** : suite serveur **897** sous seccomp ; extension `check` **163/163**, `browser` **68/68** ; pile : refus de 11 pages
  numérisées avec le nouveau message (400 immédiat), API documents **0 échec**, 8 cas web `exposed=0`, zones identiques à la
  référence, API texte 34/34, jetons 0 échec, journaux 0/633, ports sur 192.168.1.35 seulement. Détection inchangée (libellés
  seulement) : bancs de qualité et de secrets non rejoués.
- Correctif annexe : une annotation de type manquante (mypy) dans `test_pdf_pages.py` (constante PyMuPDF absente des stubs).
