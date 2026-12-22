# Compte rendu — retours du test manuel du mode forcé (2026-12-19)

Branches locales `fix/retours-2026-12-19` dans les deux dépôts (serveur depuis `feat/text-api`, extension depuis `main`).
Rien n'est poussé. Trois défauts traités ; le test manuel (collages et fichiers contrôlés sur les principaux sites d'IA dans Chrome) est
consigné ici.

## 1. Synthèse

| Défaut | Diagnostic | Résultat |
|---|---|---|
| Libellé « Fermer » invisible sur un site en thème sombre (extension) | Bouton sans couleur propre (`ButtonText`, clair sous `color-scheme: dark`) ; `:host { all: initial }` battue par toute règle de la page qui vise l'hôte | Corrigé (EXT-E-18) : 8/8 tests navigateur, AA partout, suite 93/93 |
| Photo de lettre en PDF : valeurs non masquées, zones dispersées, aucun avertissement (EXT-74) | Défaut de **lecture**, pas de recalage : page couchée ou à l'envers lue comme du bruit ; feuille tournée ou ombre forte : valeurs perdues **en passant un seuil de confiance** ; photo floue : aucun mot, aucun refus | Corrigé (D-071, EXT-77) : orientation, redressement, seconde lecture seuillée toujours analysée, refus d'une lecture insuffisante ; fichier final vérifié par un OCR orienté |
| Prénom seul tapé en minuscules en tête de phrase, non détecté (API texte) | Règle appliquée (la copie d'analyse porte le prénom en capitale) ; le NER ne retient pas un prénom seul, même capitalisé, sans indice : **cas connu « prénom seul »**, pas un défaut de mise en œuvre | Backlog point 9 (passe finale) ; phrase ajoutée au jeu indépendant (D-038), qui commence ici |

## 2. Extension : dialogue de blocage sur un site sombre (EXT-E-18)

- **Observé** : page d'imitation `tests/browser/sites/dark.css` (`color-scheme: dark` en propriété et en `meta`, couleur, police,
  fond, `text-transform` et `letter-spacing` imposés à `:root`, `body`, `*`, et `html > *` qui vise les hôtes de l'extension). Mesure par
  le protocole de débogage (`DOM.getDocument` avec `pierce`, `CSS.getComputedStyleForNode`, `CSS.forcePseudoState`), seul accès à
  une racine fermée. Avant : « Fermer » à **1,00:1** dans les états normal, survol et focus (blanc sur blanc), remplissage du texte à
  1,04:1 (`-webkit-text-fill-color` de la page), anneau de focus jaune à 1,63:1 sur fond blanc : 6 tests sur 8 en échec.
- **Correctif** (`src/content/guard.ts`) : `:host { all: initial !important }` (une règle importante de la racine fantôme l'emporte
  sur la page), `color-scheme: light`, police, couleurs et `-webkit-text-fill-color` fixés ; couleurs propres pour normal, survol,
  focus (anneau bleu `#0b57d0`, plus de 3:1) et désactivé. Mêmes mesures sur le rappel et la notification.
- **Résultats** : `tools/run.sh check` 175/175 ; `tools/run.sh browser` **93/93** (85 avant, 8 nouveaux, modes forcé et averti).

## 3. Serveur : photo d'une lettre enregistrée en PDF (D-071, EXT-77)

### 3.1 Diagnostic (laboratoire seulement, rien dans les journaux de la pile)

Outil `benchmarks/e2e/ocr_page_diagnostic.py` : conteneurs jetables de l'image `app` et d'un analyseur jetable sur un réseau interne
dédié (`obfusk8-diag`), répertoire de travail et journal d'audit en `tmpfs`. Pour chaque page : texte lu par l'OCR avec sa confiance,
chiffres agrégés, détection de l'application, superposition des boîtes OCR (bleu) et des zones (rouge) sur la page et sur l'aperçu.
Photos synthétiques d'une lettre inventée (`app/tests/synthetic_photos.py` : table texturée et colorée, rotation, perspective, ombre,
flou, bruit, JPEG, orientation EXIF respectée ou ignorée par le convertisseur, page A4 avec marges ou page de la taille de la photo).

- **Recalage : correct** dans tous les cas, y compris une page tournée par `/Rotate` (zones de l'aperçu à leur place).
- **Lecture** : lettre couchée (EXIF ignoré) : 227 « mots », confiance moyenne 40, **0 valeur lue sur 6, 13 zones sur des débris**,
  le symptôme rapporté ; à l'envers : 0/6 ; tournée de 7° : l'adresse perdue ; photo floue : 0 mot, **aucun refus**.

Le fichier synthétique annoncé (lettre inventée imprimée puis photographiée) n'était pas dans `~/obfusk8/` pendant le travail :
**non diagnostiqué**. Commande pour le faire dès son dépôt : §7, étape 1.

### 3.2 Mesures qui ont fixé la solution (25 cas, deux tirages de bruit)

| Piste | Observé | Retenu |
|---|---|---|
| Orientation (OSD de Tesseract) | Couchée et à l'envers : 0/6 → 6/6 ; mais sur une page floue elle propose 180° et la lecture tournée perd 6/6 | Seulement si la lecture est insuffisante, et seulement si elle lit mieux |
| Redressement par profil de projection | Trompé par le grain de la table (0° trouvé pour 7°) | Non ; pente des lignes de mots lues à la place (tournée de 7° : 5/6 → 6/6) |
| Seuillage adaptatif sur toutes les pages | Perd des valeurs (flou 4 : nom et carte ; bruit fort : 1 valeur) | Non comme lecture unique |
| Seuillage Sauvola de Tesseract | 303 « mots » de bruit sur un flou modéré | Non |
| Correction d'éclairage en gris | Moins bonne partout | Non |
| **Seuil de confiance seul** | Sous une ombre forte, la lecture saute la partie sombre et **passe** (81,3 / 86 %, carte perdue) | Insuffisant seul |
| **Union de deux lectures** (gris + seuillée) | Aucune valeur perdue là où l'une des deux lectures de la bonne géométrie la lit | Oui, toujours |

### 3.3 Correctif

`app/page_reading.py` (nouveau module, `mypy --strict`, ligne `COPY` dans `app/Dockerfile`, D-051) appelé par
`main._read_image_page` ; `_run_ocr` garde la confiance de chaque mot ; `_osd_rotation` (OSD sur la page à mi-résolution). Refus si la
meilleure lecture a une confiance moyenne sous 80 ou moins de 80 % de mots à 60 ou plus, sauf page blanche : « Lecture insuffisante de
la page N : reprenez la photo bien à plat, nette et éclairée, ou utilisez un scanner. » (FR/EN, 400, interface web et API documents,
aucun travail conservé, journal : chiffres et étapes seulement). Gravure avec une marge d'un pixel de rendu (`pdf_pages`) : voir §3.5.

### 3.4 Résultats (observé)

| Contrôle | Résultat |
|---|---|
| Tests nouveaux (`test_pdf_photos.py`) | Avant branchement : 4 photos perdent des valeurs, la photo illisible n'est pas refusée ; après : **39/39** ; sans la seconde lecture : 5 cas d'ombre forte sur 7 en échec |
| `app/run-tests.sh` (image construite, seccomp `app-enforce.json`) | **936 passés** (OSD de Tesseract comprise sous le profil) |
| Couverture (hors seccomp) | `page_reading.py` **99 %** (120 instructions, 0 manquante, 1 branche partielle) |
| `ruff`, `mypy --strict`, `bandit` | nouveaux fichiers sans constat ; `main.py` 76 constats ruff (inchangé) ; bandit : 3 `md5` existants |
| API documents (`e2e_documents_api flow`, chaîne complète, vrais jetons) | **37 vérifications, 0 échec** : photos couchée, à l'envers, ombre forte, tournée de 7° : 6 valeurs sur 6 masquées dans le fichier final relu par un OCR orienté ; photo illisible refusée par l'API et par l'interface web avec le même message ; PDF numérisé et « avec recherche » propres ; parité web/API `4eec9699c5d01efa` inchangée |
| Interface web, 8 cas (`e2e_document_flow`) | 8/8, `exposed=0` |
| Zones des documents (`doc_zones_snapshot`) | **identiques** sur les 16 combinaisons (`doc-zones-20261219T095800` → `doc-zones-20261219T165612`) |
| Secrets | **21/21** sous chaque thème, 0 faux (`secrets-20261219T164845`) |
| Corpus principal (garde-fou 0,953) | **0,983** sous chaque thème, 17 exposées, résultats **identiques** à `quality-20261219T102139` (`quality-20261219T170703`) |
| Durées (chaîne complète) | Photo A4 : 6,2 à 6,8 s (lecture double, OSD sur la photo couchée) ; PDF numérisé du banc (30 lignes par page) : 1 page **4,5 s**, 10 pages **46,0 s** (24,5 à 25,0 s avant) |
| Page dense de 55 lignes (OCR seul, 1 CPU, sous seccomp) | lecture simple 4,6 à 5,0 s, seuillée 4,3 à 4,5 s, **chaîne de lecture complète 9,0 à 9,3 s** (environ 5 s avant) |

### 3.5 Écart trouvé par le banc et corrigé

Le premier passage du banc a signalé « zone non noircie » sur le PDF numérisé : avec deux lectures, la zone montrée d'un mot était
la plus grande de ses deux boîtes, son bord sur le bord de la gravure, et la rangée de bord de la page reconstruite (JPEG, puis rendu)
ressortait en gris très sombre (52 à 57, 95,2 % de noir au lieu de 98 %). Aucun texte lisible, mais la zone montrée doit être noire
en entier. Test écrit d'abord (page du banc reproduite), puis gravure avec une marge d'un pixel de rendu (0,24 pt) : 0 échec.

### 3.6 Supposé, non mesuré

- Les seuils (80 / 80 %) sont mesurés sur des photos **synthétiques** ; une vraie photo peut se placer autrement (fichier annoncé non
  reçu). Sens de l'erreur choisi : refuser.
- Une valeur mal lue de la même façon par les deux lectures passe les seuils (risque résiduel, D-071) ; la perspective n'est pas
  corrigée (lue correctement jusqu'à 25 % sur les photos synthétiques).
- Le flux image direct (photo en JPEG ou PNG) n'a ni orientation EXIF ni refus : EXT-78, à décider.

## 4. Prénom seul en tête de phrase (API texte)

- **Observé** sur les images en service (`app` 792279be, analyseur 0aafa186, conteneurs jetables, réseau interne dédié, pile non
  touchée) : code identique au dépôt (empreintes de `name_hints.py`, de la liste de prénoms, de `text_api.py` et de `main.py`) ;
  indices toujours actifs sur l'API texte (`name_hints_on=True`) ; le prénom est dans la liste ; la copie d'analyse le porte bien en
  capitale ; l'analyseur ne renvoie rien, même sur la phrase écrite en capitale ou précédée de « salut, ». Détecté avec un indice
  (« je suis … », « merci … ») ou suivi d'un nom de famille. La phrase n'est pas recopiée ici : elle est la première du jeu
  indépendant (D-038), dont le contenu ne sort pas du banc.
- **Conclusion** : cas « prénom seul » connu (backlog point 9, pistes déjà listées : début de phrase suivi d'un verbe) ; consigné pour la
  passe finale. Phrase ajoutée au jeu indépendant `~/obfusk8-holdout.jsonl` (hors dépôt, D-038), créé à cette occasion.
- **Jeu indépendant** (`BENCH_CORPUS=holdout`, chiffres agrégés seulement) : 0 sur 1 sous chaque thème, conforme au diagnostic.

## 5. Point à décider : coût d'une page lue deux fois

La seconde lecture double presque le temps d'une page numérisée. Le plafond d'entrée (D-070 : 45 000 caractères, 4 500 par page
numérisée, soit 10 pages) supposait environ 5,5 s par page dense ; la page dense en prend maintenant environ 9 à 10 s analyse
comprise. Un PDF de 10 pages **denses** atteindrait l'échéance de 90 s et serait refusé en cours d'analyse (refus sûr, message de
délai). Le PDF du banc (30 lignes par page) reste à 46 s pour 10 pages. Options, non appliquées :

1. relever `PDF_OCR_PAGE_COST_CHARS` à environ 8 000 (5 pages numérisées au plus) : modification de `docker-compose.yml`, soumise à
   accord, et contraire au nombre de pages validé par D-070 ;
2. ne pas faire la seconde lecture quand la première est très sûre (par exemple 90 de confiance et 97 % de mots reconnus) : mesuré,
   aucune lecture qui perdait une valeur n'a dépassé 87,4 ; marge mince, à confirmer sur de vraies photos (risque de faux négatif) ;
3. garder tel quel : le pire cas (10 pages denses) est refusé par l'échéance ; EXT-75 (limite de temps réelle) reste le vrai
   remède, en passe finale.

Recommandation : 3 pour le prototype (aucun risque de fuite ajouté), 2 à mesurer sur le fichier réel annoncé avant de trancher.

## 6. Revue sécurité

- **Vérifié** : aucun paramètre client nouveau ; seuils fixés côté serveur ; refus en fermeture (document entier refusé, aucun
  travail conservé, place de quota libérée : test) ; journal du refus sans contenu (chiffres et étapes ; test : aucune valeur de la
  lettre dans les journaux) ; tests de bout en bout sous `seccomp/app-enforce.json`, OSD comprise (aucun appel système nouveau
  observé) ; aucune dépendance nouvelle (Pillow, PyMuPDF, pytesseract et `osd.traineddata` déjà dans l'image) ; aucune sortie
  réseau ; `docker-compose.yml`, Traefik, seccomp inchangés ; ligne `COPY` du module seule modification du Dockerfile (D-051).
- **Modèle de menace** (surface : une page photographiée) : image géante (bornée par `MAX_IMAGE_PIXELS` avant tout rendu, inchangé) ;
  page conçue pour tromper l'OSD (rotation retenue seulement si elle lit mieux) ; déni de service par une page difficile (au plus
  quatre lectures et une OSD par page, chacune bornée par `MAX_OCR_SECONDS`, échéance `MAX_DETECTION_SECONDS` vérifiée entre les
  pages, coût d'entrée EXT-75 inchangé) ; lecture vide présentée comme sûre (refus).
- **Ouvert** : EXT-75 (limite de temps réellement appliquée, bloquante pour le pilote) ; EXT-78 (flux image) ; coût d'une page lue
  deux fois à suivre avec le banc long.
- **À différer au pentest** : PDF pièges sur l'OCR (page à très fort contraste de bruit, milliers de micro-mots), temps total d'un
  document de 10 pages de photos difficiles sous charge concurrente.

## 7. Procédure de test manuel

Fichiers synthétiques dans `~/obfusk8-test-manuel` (régénérables : `benchmarks/e2e/make_manual_test_files.py`, en-tête) ;
valeurs fictives des photos 5 à 7 : Zélie Fictivon, 12 rue des Glycines, 35000 Rennes, 14/07/1961, 17 avril 2026, numéro de carte
fictif.

1. **Fichier synthétique annoncé** (dès son dépôt dans `~/obfusk8/`), diagnostic au laboratoire, sans rien écrire dans les journaux :
   `docker network create --internal obfusk8-diag` ; analyseur jetable (`docker run -d --rm --name diag-analyzer --network
   obfusk8-diag --network-alias analyzer --memory 2g ghcr.io/epicfail20/obfusk8-presidio-analyzer:0.2.0-dev`) ; puis
   `docker run --rm --network obfusk8-diag -e PRESIDIO_ANALYZER_URL=http://analyzer:3000 -v "$PWD/app/tests:/app/tests:ro"
   -v "$PWD/benchmarks:/bench:ro" -v ~/obfusk8-diag:/out -v ~/obfusk8:/in:ro -e PYTHONPATH=/app --tmpfs /data/tmp:uid=1000,gid=1000
   --tmpfs /data/audit:uid=1000,gid=1000 --entrypoint python ghcr.io/epicfail20/obfusk8-app:0.2.0-dev
   /bench/e2e/ocr_page_diagnostic.py /in/<fichier>.pdf` ; lire `~/obfusk8-diag/*-overlay.png` et `diagnostic.json` ; ensuite
   `docker rm -f diag-analyzer && docker network rm obfusk8-diag`.
2. **Interface web**, puis **onglet Documents** de l'extension : déposer `5-photo-lettre-couchee.pdf` → révision avec l'avertissement
   « Document numérisé », zones sur le nom, l'adresse, les dates et le numéro de carte (et non dispersées) ; valider ; ouvrir le
   fichier : page droite ou couchée selon le fichier, valeurs noircies, aucun texte sélectionnable.
3. `6-photo-lettre-ombre-forte.pdf` : idem, numéro de carte compris (la partie sombre de la feuille).
4. `7-photo-illisible.pdf` : refus « Lecture insuffisante de la page 1 : reprenez la photo bien à plat, nette et éclairée, ou utilisez
   un scanner. », dans l'interface web et dans l'onglet Documents.
5. Refaire le test réel : photographier la lettre inventée (téléphone tenu en mode portrait, puis paysage), « enregistrer en PDF »,
   déposer : soit les valeurs sont masquées, soit le document est refusé avec ce message ; **jamais** un fichier final avec une
   valeur lisible sans refus.
6. **Extension, site sombre** : sur un site d'IA en thème sombre (mode forcé), coller un texte brut : le dialogue montre « Fermer »
   lisible, focus sur « Traiter dans obfusk8 » ; passer la souris et tabuler sur chaque bouton : libellés toujours lisibles.
7. **Prénom seul** : la phrase du test manuel reste non détectée (cas connu, backlog point 9) ; précédée de « merci », elle l'est.

## 8. Mise à jour proposée de `CLAUDE.md` (non appliquée)

Après la ligne « Pages numérisées d'un PDF (EXT-74, D-069) » du §1, ajouter :

> **Lecture d'une page image** (D-071) : `app/page_reading.py`. Orientation (OSD) seulement si la lecture est insuffisante et retenue
> seulement si elle lit mieux ; redressement d'après les lignes de mots ; seconde lecture seuillée **toujours** analysée avec la
> première ; refus « Lecture insuffisante de la page N… » sous 80 de confiance moyenne ou 80 % de mots reconnus, sauf page blanche.
> La confiance ne mesure pas ce qui manque : toute modification se vérifie sur le fichier final relu par un OCR **orienté**
> (`test_pdf_photos.py`, `e2e_documents_api.py`) et se diagnostique avec `benchmarks/e2e/ocr_page_diagnostic.py` (laboratoire seulement).
> Une page numérisée est lue deux fois : le coût d'entrée (EXT-75) est à revoir avec elle (compte rendu des retours du 2026-12-19, §5).

## 9. Commandes de fusion (à lancer par l'humain après relecture)

Remplacées par les commandes `--ff-only` du §10 (D-072 point 4).

Image en service : `ghcr.io/epicfail20/obfusk8-app:0.2.0-dev` reconstruite depuis cette branche. Retour arrière de l'image :
`docker tag obfusk8-local:avant-d071-app ghcr.io/epicfail20/obfusk8-app:0.2.0-dev && docker compose up -d app`.

## 10. Suite : décisions du 2026-12-19 (D-072)

Même branche. **Observé** sauf mention.

- **Délai** : coût de la double lecture accepté, seuils inchangés ; un PDF refusé pour dépassement du délai affiche « Document trop long
  pour être analysé dans le délai imparti (max N s). Découpez-le en plusieurs documents plus courts… » (FR/EN, test).
- **EXT-78 corrigé** : les images déposées (PNG, JPEG : seuls formats d'image acceptés) passent par `page_reading.py` dans les deux
  accès. L'orientation EXIF est appliquée **une fois au dépôt** : le travail garde l'image droite, sans métadonnées. Cela corrige
  aussi un décalage de l'aperçu qui existait déjà : pour toute photo de téléphone, le navigateur tournait l'image mais pas les zones.
  Agrandissement avant OCR réservé aux images de 4 Mpx au plus (photo de 12 Mpx agrandie : 5 valeurs lues sur 6 en 4,1 s ; non
  agrandie : 6/6 en 2,0 s). **Gravure = zone montrée** (englobant du groupe, images et pages image des PDF) : avec deux lectures, un
  coin de zone montrée gardait le papier (gris 184), trouvé par le test de l'ombre forte.
- **Tests** (écrits d'abord : 7 échecs avant) : JPEG couché avec EXIF 6, PNG couché, JPEG à l'envers, ombre forte : 6 valeurs sur 6
  masquées, image finale relue par un OCR orienté, chaque zone montrée entièrement noire ; image floue refusée ; image blanche acceptée ;
  aperçu et zones dans le même repère. Deux tests existants adaptés (travail minimal sans regroupement ; image lue deux fois).
  `app/run-tests.sh` : **946 passés** sous seccomp ; `ruff`, `mypy --strict`, `bandit` sans constat nouveau (`main.py` : 76).
- **Chaîne complète** : API documents **48 vérifications, 0 échec** (images couchée, à l'envers, ombre forte, PNG couché : 6/6 masquées ;
  image floue refusée par l'API et par l'interface web avec le même message ; JPEG couché accepté par l'interface web ; parité
  `4eec9699c5d01efa`) ; 8 cas web `exposed=0`, le cas image toujours accepté ; zones : **0 perdue** sur 16 combinaisons, image :
  4 zones agrandies sous chaque thème (deux NIR, une carte ou IBAN, un lieu ; union des deux lectures), le reste identique
  (`doc-zones-20261219T182101`) ; corpus principal **0,983** sous chaque thème, résultats identiques (`quality-20261219T184210`) ;
  secrets **21/21** (`secrets-20261219T182353`) ; journaux : 633 valeurs des corpus et 7 valeurs de la lettre, 0 trouvée.
- **À savoir** :
  - le **nombre d'entités caviardées** compte chaque détection : un mot lu par OCR l'est une fois par lecture, donc compté deux fois
    (cas image de l'interface web : 7 zones, total 14 ; idem pour les pages image des PDF depuis D-071, journal d'audit compris).
    Zones et pixels gravés inchangés. Proposé : compter par zone ;
  - **une image sans aucun texte qui n'est pas uniforme** (photo d'une personne, d'un objet) est refusée comme illisible : la lecture
    ne distingue pas « rien à lire » de « illisible ». Avant, elle passait sans zone et l'agent pouvait dessiner des zones à la main.
    **À décider** (garder le refus, ou accepter une image sans mot avec un avertissement).
- **Fusion** : aucune divergence (cibles à jour localement et sur `origin`) : avance rapide directe, sans rebase.

```sh
cd ~/obfusk8 && git switch feat/text-api && git merge --ff-only fix/retours-2026-12-19 && git push origin feat/text-api
cd ~/obfusk8-extension && git switch main && git merge --ff-only fix/retours-2026-12-19 && git push origin main
```

## 11. Suite : décisions du 2026-12-19 (D-073)

Même branche dans les deux dépôts (les fusions précédentes étaient faites ; aucun commit sur `feat/text-api` ni sur `main`).
**Observé** sauf mention.

- **Image sans texte lisible** (lecture insuffisante ou aucun mot, image blanche comprise) : plus de refus ; génération seulement
  après la case « Aucun texte lisible détecté. obfusk8 ne détecte ni les visages ni les éléments visuels. Je confirme avoir vérifié
  cette image. » (FR/EN), dans les deux accès. Le serveur refait le contrôle **avant** de retirer le travail de la file : sans la case,
  400 et travail conservé. Zones manuelles possibles. Audit : `image_check_confirmed: true` avec le `sub` (vérifié sur la pile : deux
  lignes, extension et web, métadonnées seulement). Une page de PDF lue de façon insuffisante reste refusée (D-071).
- **Comptage par zone**, audit compris : une zone montrée non exclue compte une fois, sous le type majoritaire de ses détections.
  8 cas web : total égal au nombre de zones (image 14 → 7, CSV 33 → 30 et 31 → 28), `exposed=0`.
- **EXT-79** (défaut introduit par D-072, déjà poussé) : la nouvelle clé `image_unreadable` écrasait la clé existante (« Image illisible
  ou corrompue. ») ; rétablie ; un test refuse désormais toute clé en double dans les fichiers de traduction (il échoue sur l'état
  fusionné).
- **Visages** : backlog point 12, D-045 point 31 (à discuter pour le pilote).
- **Tests** : serveur, tests écrits d'abord (6 échecs avant), **959 passés** sous seccomp sur l'image ; aucune régression des tests
  existants malgré le comptage par zone ; `ruff`, `mypy --strict`, `bandit` sans constat nouveau (`main.py` : 76). Extension : `check`
  **178/178**, `browser` **95/95** (case visible, bouton bloqué, rien n'est envoyé avant la case, `image_checked` envoyé ensuite ;
  aucune case pour une révision ordinaire).
- **Chaîne complète** : API documents **51 vérifications, 0 échec** (image floue : confirmation demandée, refus sans la case, génération
  avec, deux zones comptées deux ; interface web : case `required`, refus puis génération) ; zones **identiques** sur les 16
  combinaisons (`doc-zones-20261219T192251`) ; corpus principal **0,983** sous chaque thème, identique (`quality-20261219T194444`) ;
  secrets **21/21** (`secrets-20261219T192627`) ; journaux : 633 valeurs cherchées, 0 trouvée.
- **Supposé** : une confirmation cochée sans vérification réelle reste possible (modèle de menace H-2 : erreur humaine et contournement
  aisé, pas initié déterminé) ; elle est journalisée.
