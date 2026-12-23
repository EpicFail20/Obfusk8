# Compte rendu — limites connues faciles à lever avant le pilote (2026-12-22)

Branche locale `feat/limites-faciles` (serveur, depuis `feat/text-api`), rien n'est poussé. L'extension n'est pas modifiée. Décisions :
D-091 (sélection), D-092 (zones non appliquées bloquantes, masquage manuel des DOCX et CSV).

## 1. Points faits

Un commit par point, tests écrits d'abord. Une image par point (`obfusk8-local:limites-p1` … `p5`) pour les mesures. Une image `avant`
a été reconstruite depuis `feat/text-api`.

| Point | Constat | Changement | Tests |
|---|---|---|---|
| D-092, en premier | EXT-89 | `_apply_manual_redactions` tronquait à `manual_zones[:200]` (alors que `MAX_MANUAL_ZONES` = 500) : les zones au-delà de 200 étaient ignorées en silence. Reproduit sur le fichier final avec 250 marqueurs. Les zones sont maintenant contrôlées avant que le travail quitte la file. Une zone illisible, invalide, hors de la page, en trop ou envoyée pour un DOCX ou un CSV donne un 400. Une zone acceptée mais non appliquée donne un 500 `redaction_incomplete`, et aucun fichier n'est produit. | `test_manual_zones_strict.py` |
| 1 | EXT-42 | Les reconnaisseurs de secrets de l'extension s'appliquent aussi au flux documents. Les libellés de secrets en en-tête de colonne (mot de passe, jeton, clé d'API, chaîne de connexion…) masquent la colonne. | `test_limites_faciles.py` |
| 2 | indices de noms | `name_hints` est actif par défaut sur tous les flux. Une étendue déjà trouvée par le NER n'est pas ajoutée une seconde fois (correctif 9f3c96f). | `test_name_hints.py`, `test_limites_faciles.py` |
| 3 | EXT-41 | PDF : à l'intérieur d'un bloc, les retours à la ligne sont lus comme des espaces, à positions identiques (téléphone coupé en fin de ligne). Tests sur le fichier final, cellules de tableau voisines comprises. | `test_limites_faciles.py` |
| 4 | EXT-40 | CSV et tableaux DOCX : un seul en-tête reconnu suffit à masquer la colonne. | `test_limites_faciles.py` |
| 5 | EXT-85 en partie | Sont maintenant retirés : le texte invisible ou presque (contraste WCAG inférieur à 1,5, par exemple gris très clair sur blanc), les métadonnées TIFF (seule la page affichée est gardée), les commentaires et boîtes JPEG 2000 (dans les fichiers et dans les PDF). EXT-85 reste 🟡, réduit à l'EMF et au masque de transparence. | `test_limites_faciles.py` |

**Recherche des autres troncatures silencieuses (D-092), web et API.** Les deux accès appellent les mêmes fonctions. Constats :
- zones invalides : elles étaient ignorées une par une, elles donnent maintenant un 400 ;
- zones pour DOCX/CSV : ignorées, maintenant 400 ;
- image DOCX inconnue : ignorée, maintenant 400 `selected_image_unknown` ;
- DOCX de plus de `MAX_DOCX_IMAGES` images : les images au-delà n'étaient pas proposées, le fichier est maintenant refusé dès l'analyse (`docx_too_many_images`) ;
- exclusion inconnue : toujours ignorée. Elle produit plus de masquage, jamais moins, donc c'est conforme à la règle.

## 2. Mesures (observé)

**Garde-fous.** Corpus principal de l'API texte : masquage 0,983, comme avant (seuil 0,953). Secrets : 21/21 sous les quatre thèmes,
0 faux SECRET sur 30 textes. 8 cas web `e2e_document_flow.py` verts, `exposed=0`. Aucun point n'a été retiré.

**Masquage du flux documents** (`doc_quality_bench.py`, 285 valeurs, sans thème) :

| Image | DOCX / CSV | PDF |
|---|---|---|
| avant | 0,965 (10 exposées) | 0,951 (14) |
| p1 (EXT-42) | 0,986 (4) | 0,972 (8) |
| p2 (indices) | 0,989 (3) | 0,975 (7) |
| p3 (EXT-41) | 0,989 (3) | 0,989 (3) |
| final | 0,989 (3) | 0,989 (3) |

Les 3 valeurs encore exposées sont des PERSON en variantes Unicode (espaces insécables, largeur nulle, NFD).

**Instantané des zones** (`doc_zones_snapshot.py --compare`, 16 travaux). p1 et p2 : aucune différence. À partir de p3, le PDF perd 3 zones
sous chaque thème. Ce sont des zones réduites : « Dr Chloé Boyer » devient « Chloé Boyer », et « Dr Chloé » devient « Chloé ». Le nom
reste couvert ; seul le titre « Dr » n'est plus masqué. Ce n'est pas une valeur annotée, et le banc de qualité ne montre aucune perte.
Le changement est consigné, sans retour arrière. Il y a aussi 2 zones LOCATION ajoutées.

**Fausses alertes par page** (`doc_false_alarms_bench.py`, 88 textes sans valeur sensible, PDF de 11 pages, même texte en DOCX) :

| Image | PDF | DOCX |
|---|---|---|
| avant | 26 zones = **2,36 / page** | 25 = 2,27 |
| p1 | 2,36 | 2,27 |
| p2 (indices) | 3,91 | 3,64 |
| final | **4,45** | 3,64 |

Les indices de noms ajoutent environ 1,5 zone à décocher par page (PERSON et LOCATION sur des prénoms qui sont aussi des mots courants).
Les 6 zones SECRET ajoutées dans le PDF final viennent du point 3. Dans deux extraits de code du corpus sans secret
(`read -s -p 'Mot de passe : '`, `if not password:`), la ligne suivante est maintenant lue comme une valeur. Ces alertes n'apparaissent
pas en DOCX.

**EXT-32 (écarté, remesuré après le point 2, pour l'information du dossier).** Mesure directe à l'analyseur : listes denses 26 → 33/48.

**Étude, mesure directe à l'analyseur** : la latence de doc64 passe de 378 à 386 ms avec les secrets. 1 fausse alerte sur 15 pièges
(`password: ********`).

## 3. Essai : l'agent peut-il masquer lui-même une valeur manquée ?

Essai sur la pile, avant le lot :

| Format | Web | Extension (API) |
|---|---|---|
| PDF texte | oui (rectangle) | oui |
| PDF numérisé | oui (rectangle) | oui |
| Image | oui (rectangle) | oui |
| DOCX | non : aucun outil, la valeur reste dans le fichier final | non : 400 `not_supported` (avant EXT-89 : zones ignorées en silence) |
| CSV | non, idem | non, idem |

Pour le DOCX, le web permet seulement de noircir des images entières. Suite : lot `feat/masquage-manuel` (D-092).

## 4. Points écartés

- **Long jeton coupé par un retour à la ligne dans un PDF** : le point 3 ne le règle pas, car l'espace coupe le jeton lui aussi. Une
  recherche sur le bloc sans retours à la ligne n'a pas été faite : le point 1 avait déjà consommé l'estimation. Ce cas est cité dans le
  dossier du pilote (§6).
- **EXT-32**, **images de moins de 7 mm** : inchangés, comme décidé.
- **Ajout d'un terme** (PDF, images) : backlog. Masquage manuel DOCX/CSV : lot suivant.

## 5. Clôture (observé)

- Suite serveur complète, en série, sur l'image finale : 1206 réussis, 0 échec (4 min 38 s).
- Extension `tools/run.sh check` : 221/221. Groupe lent : `browser` 101/101, `browser-firefox` 29/29, `e2e-lab` 6/6, `e2e-lab-firefox` 3/3.
- Journaux : `check_no_content_in_logs.py --since 2026-12-22T22:00:00` → 633 valeurs recherchées, 0 trouvée (5 conteneurs, 2 journaux d'audit).

## 6. Revue sécurité

- **Vérifié** :
  - une zone demandée et non appliquée ne produit plus de fichier ;
  - les zones sont contrôlées avant de quitter la file : un refus garde le travail ;
  - aucun texte dans les nouveaux messages ni dans les journaux ;
  - la suppression des métadonnées TIFF et JPEG 2000 reconstruit le fichier au lieu de le filtrer.
- **Ouvert** :
  - EXT-85 (EMF, masque de transparence) ;
  - jeton coupé dans un PDF ;
  - titres de civilité non masqués quand le NER ne les inclut pas.
- **À différer au pentest** :
  - fichiers TIFF et JPEG 2000 malformés ;
  - texte presque invisible à contraste limite ;
  - envoi de 500 zones à la limite.

Pile laissée sur l'image finale (`obfusk8-local:limites-p5`, étiquetée `0.2.0-dev`).
