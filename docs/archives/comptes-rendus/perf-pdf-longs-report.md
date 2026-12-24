# Compte rendu — documents longs : plafond relevé en corrigeant la cause (2026-12-23)

Branche locale `perf/pdf-longs` dans les deux dépôts, depuis `feat/text-api` (serveur) et `main` (extension), après la fusion de
`feat/masquage-manuel`. Rien n'est poussé. Décision humaine du 2026-12-23 (exception au gel des fonctionnalités), mise en œuvre
consignée en D-093. Accord donné d'avance pour `docker-compose.yml` et les `env.*.example` (délais, ressources, plafonds).

## 1. Profil : où partait le temps

**Observé** (`benchmarks/documents/pdf_long_bench.py`, nouveau banc : `_scan_pdf_pages`, `_detect_pdf` et `_cluster_detections`
dans un processus fils par document, réponses de l'analyseur mises en cache pour donner aux deux versions exactement les mêmes
entités). cProfile du PDF dense de 20 pages (162 s sous le profileur, 72 s sans) :

- 18 millions de `fitz.Rect` construits dans `_detect_pdf` : la passe 2 reconstruisait les rectangles de **toutes** les détections de
  la page pour chaque nom, variante et page (`placed=[... for d in detections if d["page"] == page_index]`) ;
- 82 256 détections pour 2 102 zones : `search_for(valeur)` renvoie **toutes** les occurrences de la valeur sur la page, donc une
  valeur écrite k fois sur une page donnait k² détections identiques par paquets ;
- 4,4 millions d'appels à `_rect_iou` (14 s) : toutes les paires d'une page ;
- `search_for` lui-même : 6 000 pages de texte refaites (4,8 s) et 2 s de recherche. L'analyseur : 2,3 s.

Le constat de départ est confirmé ; s'y ajoute la multiplication des détections, qui pesait aussi sur la mémoire (1,1 Go pour un
dense de 100 pages, au-delà du 1 Go du service) et sur la **génération** (plus de 20 min pour un dense de 20 pages : 82 256 annotations
de caviardage, sur le fil documents).

## 2. Étape 1 — optimisation, même résultat

- une page de texte par page, réutilisée par chaque recherche, avec les drapeaux que `search_for` emploie quand il la construit
  lui-même (test d'équivalence, ligatures et césure comprises) ; **aucun appel à `search_for` n'est écarté** ;
- rectangles déjà placés indexés par page, mis à jour à la demande ;
- avant le test de couverture d'un caractère, les rectangles entièrement hors du rectangle englobant de la valeur sont écartés
  (aire d'intersection nulle : même réponse, test aléatoire contre l'ancien calcul, rectangles mal formés gardés) ;
- regroupement par bandes horizontales de 16 points : deux rectangles sans bande commune ne se chevauchent pas verticalement, leur
  IoU est nulle ; mêmes groupes que la comparaison de toutes les paires (test aléatoire, rectangles non finis, inversés ou très hauts
  comparés à tous comme avant) ;
- une détection par page, rectangle, type et clé de groupe ; les copies comptées dans son poids (`weight`), que `_zone_summary`
  lit : le type majoritaire d'une zone dans l'audit est inchangé. Une copie exacte tombait toujours dans le groupe de la première
  (IoU 1) : zones, membres et clés de groupe identiques.

**Contrainte « résultat identique »** : comparaison canonique (copies fusionnées avec leur poids, zones comme ensembles de membres)
sur 34 cas : PDF denses 20 et 50 pages (2 thèmes), dense 100 pages (thème « aucun » ; le second thème de référence, 46 min de plus, n'a pas été mesuré), ordinaire 100 pages (2 thèmes), numérisés 10, 25, 50 pages, corpus de
`doc_zones_snapshot` (4 thèmes), 9 mises en page de `pdf_localization_bench` (2 thèmes). **0 différence.**

**Écart rencontré et résolu** : la première comparaison, ordonnée, signalait 20 différences (scénarios de localisation), toutes dans
l'**ordre** de la passe 2. Cause : `_name_variants` renvoie un `set`, parcouru dans l'ordre du hachage de chaque processus Python.
Preuve : le code **d'avant**, lancé deux fois (`PYTHONHASHSEED=1` puis `2`), donne 18 écarts d'ordre sur 24 cas du corpus, 0 sans
l'ordre. Le banc compare donc sans l'ordre ; constat EXT-92 (ouvert, faible).

## 3. Mesures avant / après

Banc hors chaîne (analyseur en cache, VM de 4 vCPU, un document à la fois ; « avant » = `feat/text-api`) :

| Document | Zones | Avant : durée | Avant : mémoire du fils | Après : durée | Après : mémoire du fils |
|---|---|---|---|---|---|
| Dense 20 pages | 2 102 | 72 s | 234 Mo | 3,7 s | 150 Mo |
| Dense 50 pages | 5 180 | 439 s | 531 Mo | 11,2 s | 180 Mo |
| Dense 100 pages | 10 541 | 2 757 s (46 min, thème « aucun » seul) | 1 146 Mo (au-delà du 1 Go du service) | 31,6 s | 234 Mo |
| Ordinaire 100 pages | 460 | 48 s (refusé à l'entrée : ~260 000 car.) | 320 Mo | 9,9 s | 254 Mo |
| Numérisé 10 pages | 600 | 25,9 s | 290 Mo | 25,2 s | 221 Mo |
| Numérisé 25 pages | 1 500 | 64,3 s | 333 Mo | 63,4 s | 264 Mo |
| Numérisé 50 pages | 3 000 | 130 s (refusé à l'entrée) | 402 Mo | 128 s | 335 Mo |

Génération (fil documents du processus `app`) : dense 20 pages plus de 20 min avant (sonde arrêtée), 2,6 s après ; dense 100 pages
13,6 s, 234 Mo.

À travers la chaîne, sur la pile du laboratoire sous `seccomp/app-enforce.json` (`e2e_documents_api.py long`, nouvelle image) :

| Document | Durée | Zones | Pic mémoire du conteneur `app` | Pic CPU `app` | Analyseur |
|---|---|---|---|---|---|
| Dense 100 pages | 44,4 s | 10 541 | 309 Mio | 97 % | 1 138 Mio, 53 % |
| Numérisé 50 pages | 134,1 s | 3 000 | 404 Mio | 100 % | 1 148 Mio, 17 % |

**Cibles atteintes** : 100 pages denses et 50 pages numérisées sont acceptées et traitées dans le délai.

## 4. Étape 2 — file, délais, progression

- **Analyses hors du fil documents** : chacune attend son processus fils sur son propre fil ; aperçus, générations et recherches de
  termes des autres agents ne passent plus derrière un long document. `MAX_CONCURRENT_ANALYSES` analyses à la fois (1 par défaut),
  **une par agent** ; une annulation pendant l'attente est prise en compte.
- **Délai** : `MAX_DETECTION_SECONDS` 90 → **300 s** (50 pages numérisées en 134 s mesurés, 4,5 à 5,6 s par page selon la page :
  marge d'un facteur 2) ; marge d'arrêt inchangée (10 s).
- **Attente d'un autre agent pendant un long document** (`e2e_documents_api.py concurrent`, l'agent 1 envoie un PDF numérisé de
  30 pages, l'agent 2 un document 15 s plus tard) :

| Configuration | Document court de l'agent 2 | Long de l'agent 1 | Pic `app` |
|---|---|---|---|
| 1 analyse à la fois, 1 CPU | 65,9 s (en file) — PDF texte d'une page | 81,6 s | 359 Mio |
| 2 analyses, 1 CPU | 0,5 s — PDF texte d'une page | 81,6 s | 342 Mio |
| 2 analyses, 1 CPU | 15,6 s — PDF numérisé de 3 pages | 88,8 s | — |
| 2 analyses, 2 CPU | **8,3 s** — PDF numérisé de 3 pages (son temps seul) | 81,6 s | 385 Mio, 195 % |

- **OCR de plusieurs pages en parallèle** (`pdf_long_bench.py ocr-parallel`, 6 pages, 2 processus, mêmes mots) : ×0,99 sur 1 CPU,
  ×1,99 sur 2 CPU. Non mis en œuvre : le second CPU sert déjà deux analyses d'agents différents. Double lecture et refus d'une page
  mal lue inchangés.
- **EXT-91, trouvé en mesurant** : sur la pile réelle comme dans un conteneur jetable, la page 1 d'un PDF numérisé dépassait
  l'échéance OCR de 60 s (refus), avec ou sans seccomp, avec ou sans quota CPU ; Tesseract ouvre un fil OpenMP par CPU de l'hôte.
  `OMP_THREAD_LIMIT=1` : 2,5 s par page, mêmes mots. Corrigé dans `docker-compose.yml` et `app/run-tests.sh`.
- **Progression et annulation** : page d'attente web « Page 34 sur 80 » (barre déterminée) ou « En attente : un autre document est
  en cours d'analyse » ; API documents : `?progress=1` ajoute `{"queued", "page", "pages"}` (sur demande seulement : une extension
  d'avant reçoit exactement les deux champs qu'elle vérifie) ; l'onglet Documents de l'extension l'affiche ; l'annulation existait
  déjà sur les deux accès et marche aussi pendant l'attente.
- **Dimensionnement proposé** : service `app` à **2 CPU et 2 Go** (fait), `MAX_CONCURRENT_ANALYSES=2` **recommandé** au pilote
  (laissé à 1 par défaut, voir §8) ; l'analyseur garde 1,5 CPU et 2 Go (pic mesuré 1 148 Mio).

## 5. Étape 3 — autres limites

| Limite | Avant | Après | Mesure ou raison |
|---|---|---|---|
| `MAX_PDF_PAGES` | 70 | 120 | cible 100 pages ; la révision charge tous les aperçus d'un coup, sous la rafale du routeur des aperçus (150) |
| `MAX_UPLOAD_MB` + `upload-bodylimit` | 25 Mo / 27 Mo | 50 Mo / 52 Mo | PDF numérisé synthétique : 180 Kio par page ; un vrai scan 300 dpi en gris : 0,2 à 0,8 Mo par page (supposé) |
| Mémoire du service `app` | 1 Go | 2 Go | documents en attente gardés en mémoire (20 × 50 Mo au pire) ; pics mesurés 309 à 404 Mio |
| Mémoire des aperçus | — | inchangée | rendu à la demande, une page à la fois sur le fil documents, rien n'est gardé |
| `JOB_REVIEW_TTL_SECONDS` | 600 s | 3 600 s | relire 100 pages ; au-delà la révision est perdue (dit dans le dossier du pilote) |
| `FILE_TTL_SECONDS` | 180 s | inchangé | le fichier final attend le téléchargement ; la génération d'un dense de 100 pages prend 13,6 s |
| Délais de l'extension | — | inchangés | aucun délai global pendant l'analyse (une requête d'état par seconde) ; identifiant gardé 15 min > 310 s ; requêtes de 300 s |
| `MAX_MANUAL_ZONES`, `MAX_EXCLUDED_IDS` | 500, 2 000 | inchangés | par document : 5 rectangles et 20 exclusions par page sur 100 pages ; corps de génération de l'API : 79 Kio au pire avec ces valeurs (calculé, coordonnées en pleine précision) pour un plafond de 128 Kio, peu de marge pour les relever |

## 6. Étape 4 — nouveau plafond

Après correctif, le coût suit le texte et les pages numérisées, plus le nombre de valeurs : le plafond en caractères est **gardé et
relevé** plutôt que remplacé. `MAX_PDF_ANALYSIS_CHARS` 60 000 → **400 000** (environ 120 pages denses ; l'ordinaire de 100 pages,
~260 000, passe), `PDF_OCR_PAGE_COST_CHARS` 4 500 → **8 000** (50 pages numérisées au plus). Le délai reste le dernier rempart : un
document refusé à l'entrée ou à l'échéance l'est avec le message existant, qui propose de le découper ; le processus fils est tué,
**aucun résultat partiel** n'est gardé (`test_document_child_process.py`). Valeurs documentées dans `docker-compose.yml`, les deux
`env.*.example`, le guide de déploiement et le dossier du pilote (FR/EN), le contrat d'API (FR/EN).

## 7. Vérifications de clôture

Image `app` reconstruite (`docker compose -f docker-compose.yml -f docker-compose.build.yml build app`), pile du laboratoire, profil
seccomp bloquant, `MAX_CONCURRENT_ANALYSES=2` dans le `.env` du laboratoire.

| Vérification | Résultat |
|---|---|
| `app/run-tests.sh` (suite complète, seccomp, sans réseau) | **1313 réussis** en 294 s |
| Couverture du code nouveau (hors seccomp) | `main.py` : 213 lignes nouvelles sur 214 ; `document_worker.py` : le code non compté tourne dans le processus fils (testé par `test_child_reports_progress_before_its_answer`) |
| ruff, mypy strict (`document_worker`, `documents_api`), bandit | verts ; aucun constat bandit nouveau (8 dans `main.py` avant et après) ; `_detect_pdf` passe de 52 à 55 instructions (PLR0915 déjà levé avant) |
| `pdf_long_bench.py compare` | 34 cas identiques |
| `e2e_document_flow.py` (8 cas web) | 8/8, `exposed=0` partout |
| `e2e_documents_api.py flow` | 65 contrôles, **0 échec** (troisième passage : le premier a perdu son jeton de 120 s pendant un OCR bloqué du conteneur client, EXT-91 ; le deuxième a trouvé le quota occupé par les travaux du premier) |
| `e2e_documents_api.py long` et `concurrent` | §3 et §4 |
| `doc_zones_snapshot.py --compare` (16 combinaisons) contre `doc-zones-20261223T192513.json` | **0 perdue, 0 étendue, 0 ajoutée** (`doc-zones-20261223T223720.json`) |
| `web_review_page.sh` | 0 échec |
| `check_no_content_in_logs.py` depuis le début des essais | 633 valeurs cherchées, **0 trouvée** (journaux, audit, audit de l'extension) |
| Extension `tools/run.sh check` | 227 réussis (2 nouveaux) ; un premier passage a échoué sur `pack-crx` (sortie de construction absente), vert ensuite sans changement |
| Extension `tools/run.sh browser` | 101/102 sous charge : `guard.test` (lecture de 25 Mo, seuil de 50 ms, 129 ms mesurés pendant la suite serveur) ; rejoué seul : 18/18, 5 ms |
| Groupe lent de l'extension (`SLOW=1`) | browser 103/103 ; browser-firefox 29/29 (ESR et release) ; e2e-lab 6/6 ; e2e-lab-firefox 3/3 (ESR et release) |
| `check_final_document.py` sur les fichiers de `e2e-lab` | PDF et PDF numérisé verts ; **1 échec** : DOCX sans image au lieu d'un carré noir, sans lien avec ce lot (EXT-94, ouvert) |

## 8. Écarts, points à valider, constats

- **Règle du drapeau désactivé** (CLAUDE.md §3) contre la cible « sans bloquer les autres agents » : appliquée la plus stricte,
  `MAX_CONCURRENT_ANALYSES` vaut 1 par défaut ; 2 est recommandé (mesuré) et écrit dans le guide de déploiement. **À décider.**
- Le journal écrit moins de détections (`%d détection(s)`) pour un PDF où une valeur se répète sur une page ; les zones, l'audit
  (`entities_found`, compté par zone et pondéré) et le fichier final sont inchangés.
- Échéance plus longue de la révision : un travail abandonné garde sa place dans le quota de l'agent (3) jusqu'à une heure ; vu en
  rejouant un banc (429), levé par l'annulation, ou ici par un redémarrage d'`app`.
- `.env` du laboratoire aligné (25 → 50 Mo, 600 → 3 600 s, 70 → 120 pages ; sauvegarde gardée hors du dépôt) ; `MAX_CONCURRENT_ANALYSES=2`
  ajouté pour les essais.
- Constats : **EXT-91** ajouté, résolu ; **EXT-92** (ordre de la passe 2 non reproductible), **EXT-93** (génération d'un long PDF
  sur le fil documents, 13,6 s pour 100 pages denses) et **EXT-94** (DOCX final de l'extension sans image) ajoutés, ouverts. EXT-25 (VM sous le minimum) n'est plus exact : la VM a
  désormais 4 vCPU et 8,7 Go (observé), à mettre à jour par l'humain.
- **CLAUDE.md §1 n'est plus exact** sur deux lignes, mise à jour proposée : « Ressources : `app` a un CPU, 1 Go » devient deux CPU et
  2 Go ; « Seuils de coût d'entrée… à remesurer (`e2e_documents_api.py long`) » peut citer aussi `pdf_long_bench.py`.
- **Supposé, non mesuré** : taille réelle d'un scan hospitalier ; durée d'une page numérisée très dense au-delà des 5,6 s connues ;
  génération d'un PDF numérisé long (pages reconstruites en images).

## 9. Revue sécurité

**Vérifié** : aucune nouvelle route, aucun nouveau routeur Traefik ; le paramètre `progress` ne fait que lire l'état de l'analyse de
l'appelant (même contrôle de propriétaire, 404 pour un autre) ; la progression du fils est validée par le parent (deux entiers, page
≤ pages) avant d'être gardée ; un fils qui inonde le tuyau de rapports reste soumis à l'échéance et à l'annulation (test) ; le
regroupement par bandes borne la hauteur indexée (rectangle de plus de 256 bandes comparé à tous : une coordonnée forgée ne fait
pas boucler l'index) ; garde-fous de détection inchangés (aucune zone changée, mesuré) ; plafonds relevés avec la mémoire du service
et le plafond de corps de Traefik alignés ; aucun contenu dans les journaux (nombres et pages seulement) ; seccomp inchangé, essais
de bout en bout sous le profil bloquant. **Ouvert** : EXT-93 ; un agent peut occuper une analyse 5 minutes avec un PDF juste sous le
plafond (borné : une par agent, quota de 3 documents en attente, plafond commun). **À différer au pentest** : épuisement par
plusieurs comptes coordonnés envoyant de longs documents (EXT-59).

## 10. Fusion

```sh
# serveur
cd ~/obfusk8 && git switch feat/text-api && git merge --ff-only perf/pdf-longs
# extension
cd ~/obfusk8-extension && git switch main && git merge --ff-only perf/pdf-longs
```

## 11. Compléments avant fusion (2026-12-24, D-094)

Demandés par l'humain après validation du lot : EXT-94, mémoire, équité, EXT-92 ; puis, le même jour, taille cible portée à 4 Go,
4 CPU et 3 analyses (mesure reportée à la VM agrandie), plafond au coût réel, mémoire non rendue, EXT-93.

**Observé**

- **EXT-94** : retrait voulu de l'image du DOCX de test (liée, dessinée nulle part ; D-082). En vérifiant les positions, une image VML
  désignée par `o:relid` disparaissait du fichier final depuis 04e5d14, masquée ou non : corrigé. Huit positions, masquée et non
  masquée (`test_docx_images_kept.py`). Le contrôle `check_final_document.py`, lancé à la main, n'était pas dans la liste de clôture
  de D-082 : `e2e-lab` le lance désormais et échoue avec lui (vérifié en échec sur les fichiers de la clôture précédente).
- **Équité** : une analyse par agent était déjà la règle ; une place libérée allait au hasard (test en échec une fois sur deux).
  File par agent servi le moins récemment.
- **Mémoire, première mesure à 2 Go** (arrêtée sur décision) : 15 documents de 48 Mio en révision et 1 à 2 analyses : pic de
  2,06 Go sur 2,15. Un processus d'analyse d'un scan couleur à 300 dpi prend ~470 à 520 Mo (20 ou 50 pages). Un document en
  révision coûte 1,2 à 1,65 fois son fichier (58 à 79 Mio pour 48 Mio, 8 000 détections). L'annonce de « 2 copies en plus par
  analyse » était fausse (zones mémoire voisines fusionnées, mal comptées) : pendant l'analyse, le parent ne garde que le fichier ;
  le résultat revenu le remplace.
- **Mémoire non rendue** : 618 Mo restaient après suppression de tous les documents. Cause : cache d'images décodées de MuPDF
  rempli par les aperçus (467 Mo pour 3 tours d'aperçus de 20 pages couleur, rendus par `store_shrink(100)`). Avant correctif,
  essai de cycles (4 scans de 20 pages par cycle : dépôt, analyse, aperçus, génération, suppression) : 316, 444 puis 505 Mio après
  suppression. Après correctif, 12 cycles : 398, 423, puis un palier de 429 à 431 Mio du 6ᵉ au 12ᵉ cycle, alors que le pic en
  révision reste à 431 Mio : la mémoire est réutilisée d'un cycle à l'autre, pas de fuite. `malloc_trim(0)` en rend encore 89 Mio
  (pages libres gardées par l'allocateur) ; le reste (342 contre 227 Mio au départ) est le tas de Python après usage.
- **Plafond au coût réel** : chaque document compte ce qu'il garde (objets parcourus), une analyse deux fois son fichier ; refus à
  l'entrée ; valeur provisoire 200 Mo.
- **EXT-93** : génération dans un processus fils, hors du fil documents ; fichier identique ; révision rendue à tout échec.
- **EXT-92** : 35 cas identiques avec l'ordre entre deux graines ; 0 écart de zones contre la référence.

**Supposé, à mesurer** sur la VM agrandie : pire cas mémoire avec 3 analyses et 3 générations, valeur définitive de
`MAX_PENDING_MB`, dimensionnement (au moins 6 vCPU et 8 Go estimés).

**Clôture** (observé, 2026-12-24) : serveur 1 369 tests (`app/run-tests.sh`, sous seccomp) ; couverture des lignes ajoutées
144/152 (les 2 refus au démarrage sont testés dans un sous-processus) ; ruff (une remarque de plus dans `main.py`, nombre de paramètres
de `_generate_kind`, comme les autres fonctions de génération), mypy strict, bandit inchangés ; `e2e_documents_api.py` `flow` 65 OK
0 échec (le banc rejoue désormais un 429 de Traefik, atteint plus tôt depuis que l'analyse est plus rapide), `cap` et `equity` 0 échec ;
`e2e_document_flow.py` 8/8, aucune valeur exposée ; 16 combinaisons de zones identiques ; page de révision web 0 échec ;
`pdf_long_bench.py` 35 cas ; extension `check` 228, `browser` 104 et `browser-firefox` 29 par version (`SLOW=1`), `e2e-lab` 6/6 et
contrôle des fichiers finaux 0 échec, `e2e-lab-firefox` 3/3 par version ; journaux : 633 valeurs, 0 retrouvée. Un test Firefox
(mode forcé, `guard.js` interrompu par le délai de Firefox) a échoué une fois sous la charge de l'essai de cycles ; rejoué seul, vert.

**Revue sécurité** : aucune nouvelle route ; le plafond refuse à l'entrée et ne retire rien ; la génération isolée ajoute un processus
fils par génération (même mécanisme que l'analyse, sous seccomp, essais de bout en bout sous le profil bloquant), bornée par
`MAX_CONCURRENT_ANALYSES` et l'échéance ; les fichiers partiels sont effacés ; `store_shrink` ne fait que libérer de la mémoire.
Exposition d'un secret de laboratoire jetable (D-049) : les mots de passe des comptes de test sont apparus une fois dans la sortie
d'une commande de la session (lecture d'étiquettes mal découpée), rien n'a été écrit ni envoyé.
