# Compte rendu — masquage manuel des DOCX et CSV (2026-12-23)

Branche locale `feat/masquage-manuel` dans les deux dépôts, depuis `feat/text-api` (serveur) et `main` (extension), après la fusion de
`feat/limites-faciles` (validé le 2026-12-23). Rien n'est poussé. Décisions : D-092 (plan validé le 2026-12-23, précisions consignées),
D-091 (validation du lot précédent). Accord du 2026-12-23 pour un routeur Traefik dédié (`app-terms`).

## 1. D'abord : les 3 noms encore exposés (EXT-90)

**Observé.**
- Les 3 PERSON exposés par le banc du flux documents à la clôture de D-091 sont un même nom, « AS Anaïs Mercier – poste 8542 », dans
  trois variantes d'une même invite (espaces fines insécables, largeur nulle, NFD : q-0101, q-0133, q-0165).
- La normalisation n'est pas en cause : `normalize_for_analysis` donne aux quatre variantes exactement le texte de la variante de base,
  q-0017. Cette variante n'était pas dans la sélection du banc documents, mais elle était déjà manquée par l'API texte.
- Le NER ne voit pas ce nom. Les indices de noms ne le rattrapaient pas : « AS » (aide-soignant·e) manquait à la liste des mots de
  fonction, qui contient pourtant « IDE », « IBODE », « IADE » et « ASH ».

C'était donc un oubli de mise en œuvre, corrigé ainsi :
- « as » est ajouté aux mots de fonction ;
- le test sur le fichier final (PDF à police intégrée, DOCX, CSV ; quatre variantes) échoue sur l'image de D-091 et passe après le
  correctif.

`ext46_bench.py`, mesuré contre un analyseur jetable sur un réseau interne, supprimé ensuite :

| Mesure | Avant | Après |
|---|---|---|
| Corpus principal, sous chaque thème | 0,983 (17 exposées) | **0,987 (13)** |
| q-0017 et ses 3 variantes | exposées | couvertes |
| Nouvelles fuites | — | aucune |
| Mots pièges touchés | 17/111 | 17/111 |
| Faux positifs du corpus principal | 132 | 132 |
| Secrets | 21/21 | 21/21 |

Le banc a d'abord reproduit la référence de la pile (0,983, 17 exposées).

Constat EXT-90 ajouté, résolu.

## 2. Ce qui est fait

**Une seule recherche, sur le serveur** (`app/manual_terms.py`, nouveau module, mypy strict) :
- **Normalisation et comparaison** : texte normalisé par `text_normalization`, puis replié caractère par caractère sans changer la
  longueur (minuscules, sans accents, tout tiret devient « - »).
- **Mots entiers** : un bord du terme qui est une lettre ou un chiffre ne doit pas toucher une autre lettre ou un autre chiffre. `_`,
  `-`, l'apostrophe et la ponctuation sont des limites de mot.
- **Espaces et caractère des termes** : une suite d'espaces du terme correspond à n'importe quelle suite d'espaces du texte. Le terme
  est du texte littéral (`re.escape`), jamais un motif.
- **Positions** : elles sont ramenées au texte d'origine. Un caractère invisible situé dans une occurrence est couvert par elle.
- **Index** : il est construit à la première recherche et garde le texte replié du document. Il disparaît avec le travail (D-015).

**Routes** :
- Web : `POST /api/terms/{job_id}`. Corps JSON `{"term": …}`, jamais dans l'URL. Origine exigée, `Content-Type: application/json`
  exigé (un formulaire d'un autre site ne peut pas l'envoyer), propriétaire contrôlé (404 sinon). Plafond de 8 Kio dans l'application
  et dans Traefik (routeur `app-terms` : 60 requêtes par minute et par utilisateur).
- Extension : `POST /api/v1/documents/{job_id}/terms`, sous le routeur `app-docs` existant.
- Les deux appellent `main.manual_term_for`.
- La recherche tourne dans le groupe de fils de Starlette, pas sur le fil des documents : elle ne doit pas attendre derrière la
  détection d'un autre agent.

**Ce qui est montré est ce qui est masqué** :
- Le serveur garde les occurrences avec le travail, sous un identifiant de terme. La page ne renvoie que l'identifiant du terme et les
  identifiants des occurrences décochées.
- La finalisation applique exactement ces intervalles, comme des détections de type `MANUEL`.
- Si le même texte est ajouté deux fois, c'est le même terme.

**Révision** :
- Web et extension : chaque occurrence est surlignée et peut être décochée ; le terme entier peut être annulé.
- Le nombre d'occurrences est affiché, y compris celles qui se trouvent au-delà de la coupe de l'aperçu (elles sont masquées aussi).
- Rappel affiché : les images du document ne sont pas couvertes.
- Un graphique ou un SmartArt où figure le terme demande la confirmation d'EXT-83 s'il est conservé. Le serveur le vérifie aussi
  (`_checked_kept_objects`).

**Refus avant la sortie de file** (D-092), chacun avec un message traduit qui ne cite jamais le terme :
- terme inconnu à la finalisation ;
- terme trop court (moins de deux lettres ou chiffres), trop long (`MAX_TERM_CHARS`, 200) ou introuvable ;
- ~~trop d'occurrences~~ : retiré par le complément 2 (§7), plus aucun refus pour fréquence ;
- trop de termes (`MAX_MANUAL_TERMS`, 50) ;
- document PDF ou image.

**Erreur 500 `redaction_incomplete`** (vérifiée comme demandé) :
- Le travail est remis dans la file ; rien n'est écrit.
- La page web génère désormais par `fetch` : le message s'affiche au-dessus de la révision, qui reste telle que l'agent l'a laissée
  (exclusions, zones, termes, confirmations).
- L'extension gardait déjà la révision et affiche le message du serveur avec l'identifiant de requête.
- Corrigé au passage, du même genre que D-092 :
  - une image DOCX non appliquée était attrapée comme une exception quelconque : erreur 400 « fichier corrompu » et travail perdu.
    Désormais : 500, travail conservé ;
  - un bloc DOCX ou CSV hors limites était sauté en silence ; il bloque désormais la génération.

**Journaux, audit, effacements** :
- Journal : « terme ajouté à la main, N occurrence(s), M objet(s) ».
- Audit : `manual_terms` et `manual_term_occurrences`, présents seulement s'il y a un terme.
- Le terme n'est jamais conservé côté serveur (seulement des positions). Côté extension, il reste en mémoire de la page, n'est jamais
  stocké et disparaît avec les effacements.

**Drapeau** `ENABLE_MANUAL_TERMS`, désactivé par défaut. Il est déclaré dans `docker-compose.yml` et dans les deux `env.*.example`,
avec `MAX_MANUAL_TERMS`, `MAX_TERM_CHARS` et `MAX_TERM_OCCURRENCES_SHOWN` (complément 2). Il est activé dans le `.env` du laboratoire.

**Contrat** : `term_search` dans la révision, route `…/terms`, champs `manual_terms` et `excluded_term_occurrences` à la finalisation,
500 avec travail conservé (FR et EN). `api_version` reste 1.0 (D-041).

## 3. Écarts et points à valider

- **`doc-auth-errors` absent du routeur `app-terms`**, alors que l'accord le citait. J'ai suivi `app-cancel` : la page appelle la route
  par `fetch` et doit recevoir le vrai 401 ou 403. Une redirection vers la connexion serait illisible pour le script.
- **Changements visibles même drapeau désactivé** :
  - la génération web passe par `fetch` (correctif de D-092 ; le résultat s'affiche comme avant) ;
  - la révision de l'API porte `term_search: false` ;
  - les deux corrections ci-dessus (image DOCX, bloc hors limites) s'appliquent aussi.
  Tout le reste est inchangé, vérifié par `test_desactive_page_strictement_inchangee_et_route_absente`.
- **Décocher une occurrence se fait à la souris** (web et extension). Au clavier, l'agent peut annuler le terme entier, pas une seule
  occurrence. À reprendre si les retours du pilote le demandent.
- **Une occurrence dans un graphique ou un SmartArt n'est pas masquée dedans** : l'objet est conservé ou retiré en entier. C'est la
  règle d'EXT-83, à laquelle s'ajoute la confirmation.

## 4. Mesures et vérifications (observé)

- **Tests serveur nouveaux** :
  - `test_manual_terms.py` (29) : correspondance, mots entiers, Unicode, refus, positions UTF-16 ;
  - `test_manual_terms_flow.py` (39), sur le fichier final : DOCX (corps, mot coupé en deux segments, en-tête, pied de page, note,
    tableau, NBSP, NFD, largeur nulle), CSV, occurrence décochée, terme annulé, au-delà de l'aperçu, graphique (confirmation),
    refus, 500 avec travail conservé, journaux et audit sans le terme, page web, drapeau désactivé, routes web et extension, routeur
    Traefik aligné.
- **Tests de l'extension** : unitaires (lecture stricte de la réponse, requête de génération, appel client, texte jamais dans l'URL) ;
  navigateur (parcours DOCX complet avec graphique et occurrence décochée ; terme annulé dans un CSV ; rien dans le stockage).
- **Page web dans Chromium**, avec la vraie page de révision et un serveur simulé (script non versionné) : 25 vérifications.
  Parmi elles :
  - terme dans le corps ;
  - occurrences surlignées sans changer le texte ;
  - clic sur une occurrence située dans une zone détectée : la zone n'est pas décochée ;
  - annulation ;
  - confirmation du graphique ;
  - erreur 500 affichée, révision et confirmation conservées, seconde tentative envoyée ;
  - identifiants seuls à la génération.
- **Bout en bout sur la pile** (`e2e_documents_api.py terms`, sous seccomp bloquant) : 0 échec.
  - DOCX à 6 occurrences et CSV à 2 : web et extension trouvent les mêmes occurrences ;
  - fichier final : seule l'occurrence décochée reste, résultats web et extension identiques ;
  - sans Origin : 403 ; corps de 9 Kio : 413 dans Traefik.
  - Observé au passage : le vrai NER prend « repère zzq » pour une PERSON dans certains blocs (propagée ensuite). Une occurrence
    décochée y reste masquée par sa propre zone, ce qui est attendu. Le cas e2e décoche donc une occurrence dans un bloc sans
    détection.
- **Lint et types** : ruff, mypy strict sur les nouveaux modules ; `main.py` a exactement les mêmes avertissements qu'avant le lot.

## 5. Clôture (observé)

- **Serveur** :
  - suite complète en série sur l'image finale (`obfusk8-local:mm-3`) : 1288 réussis, 0 échec (5 min 02 s) ;
  - `e2e_documents_api.py flow`, qui inclut les termes : 0 échec ;
  - `e2e_document_flow.py` : 8 cas verts, `exposed=0`.
- **Extension** :
  - `tools/run.sh check` : 225/225 ;
  - groupe lent : `browser` 103/103, `browser-firefox` 29/29 (ESR et version courante), `e2e-lab` 6/6, `e2e-lab-firefox` 3/3.
- **Bancs documents**, drapeau activé :

  | Mesure | Avant le lot | Après |
  |---|---|---|
  | Masquage DOCX, CSV et PDF | 0,989 | **1,0** (285/285, 0 exposée ; effet d'EXT-90) |
  | Zones (instantané comparé à la fin de D-091) | — | aucune perte, aucun ajout |
  | Fausses alertes par page, PDF | 4,45 | 4,45 |
  | Fausses alertes par page, DOCX | 3,64 | 3,64 |

- **Journaux** : `check_no_content_in_logs.py --since 2026-12-23T06:00:00` → 0 valeur retrouvée sur 633. Les termes des essais
  (« repère zzq leurre », « Kélorn Vexit ») apparaissent 0 fois dans les journaux d'app, Traefik, oauth2-proxy et de l'analyseur, et
  0 fois dans les deux journaux d'audit.
- **Liens de la documentation** : aucun lien cassé, dans les deux dépôts.
- **Pile** : laissée sur l'image finale, avec `ENABLE_MANUAL_TERMS=true` dans le `.env` du laboratoire. L'étiquette
  `obfusk8-local:limites-p5` reste disponible pour revenir en arrière.

## 6. Revue sécurité et modèle de menace de la nouvelle surface

- **Entrée géante** : corps de 8 Kio (web) ou 128 Kio (extension), terme de 200 caractères au plus, document déjà borné par ses
  limites d'entrée.
- **Unicode piégeux** : la recherche porte sur le texte normalisé, avec correspondance des positions. Tests : NBSP, largeur nulle,
  NFD, tirets, apostrophes.
- **Expression coûteuse** : aucun motif fourni par le client (texte échappé).
- **Déni de service** : la première recherche normalise le document (environ 0,75 s par million de caractères, mesuré), une seule fois
  par travail. Limites de débit par utilisateur, 50 termes par document. La recherche ne passe pas par le fil des documents.
- **Concurrence** : ajout du terme sous le verrou des travaux. Une recherche pendant la finalisation est sans effet sur celle-ci.
- **Énumération** : un travail d'un autre agent ou inconnu donne le même 404.
- **Requêtes entre sites** : origine exacte et corps JSON exigés.
- **Journaux** : vérifié par test (journal capturé, événement d'audit) et sur la pile (§5).
- **À différer au pentest** (ligne ajoutée au périmètre, FR et EN) :
  - occurrences montrées mais non masquées dans le fichier final ;
  - terme d'un autre agent ;
  - terme coûteux ;
  - terme dans un journal ;
  - requête depuis un autre site.

## 7. Compléments demandés à la validation (2026-12-23)

Lot validé, écarts compris ; quatre compléments sur la même branche, avant la fusion (D-092 point 5).

**1. Activation.**
- Le guide de déploiement du pilote (FR/EN) fixe `ENABLE_MANUAL_TERMS=true`.
- Deux vérifications sont ajoutées aux contrôles avant ouverture : `printenv` dans le conteneur, et un essai sur un DOCX fictif (nombre
  affiché, texte absent du fichier téléchargé).
- Le drapeau reste désactivé par défaut.

**2. Terme fréquent.**
- Ancienne limite : 2 000 occurrences, au-delà la recherche était refusée. Un nom qui revient des centaines de fois dans un long dossier
  pouvait donc bloquer un document accepté à l'analyse.
- Nouvelle règle : **aucun refus pour fréquence**. Toutes les occurrences sont masquées. Les `MAX_TERM_OCCURRENCES_SHOWN` (2 000,
  autant que `MAX_EXCLUDED_IDS`) premières sont surlignées une à une ; les autres sont comptées (« non surlignées, masquées aussi »).
- Stockage compact : 12 octets par occurrence, identifiant calculé à partir du numéro du terme et du rang de l'occurrence.
- L'index du document est construit **dans le processus fils de l'analyse**, plus à la première recherche : sur un CPU, il coûte plus
  d'une seconde pour un long document, ce qui pénalisait le fil unique.

Mesure (`benchmarks/documents/manual_terms_cost.py`, 1 CPU, 1 Go, au-delà de ce que l'analyse accepte en 90 s) :

| Cas | Caractères | Occurrences | Index (fils) | Recherche (fil principal) | Gardé par terme | Réponse | Préparation de la génération |
|---|---|---|---|---|---|---|---|
| Le nom dans chaque paragraphe | 2,5 M | 23 584 | 1,19 s | 0,08 s | 276 Ko | 200 Ko | 0,02 s |
| Pire cas : le nom seul répété | 2,47 M | 190 000 | 1,16 s | 0,16 s | 2,2 Mo | 203 Ko | 0,12 s |

Ce que l'agent fait en cas de refus (dossier du pilote §6, FR/EN) :
- moins de deux lettres ou chiffres, ou plus de 200 caractères : sélectionner un passage plus court, par exemple le nom seul ;
- plus de 50 textes : annuler les textes inutiles ;
- texte introuvable : vérifier la sélection.

Un texte refusé n'est jamais masqué : ne pas générer tant qu'il reste visible.

**3. Clavier.**
- Constat : le défaut touchait aussi les détections ordinaires (`span` du texte, `div` des zones des PDF et images) et les zones tracées
  de la page web. Toutes se prennent maintenant au clavier : focus visible, Entrée ou Espace, `role` et `aria-checked` qui annoncent
  l'état ; une zone tracée est un bouton qu'Entrée retire.
- Dans l'extension, les zones étaient déjà des boutons. Les occurrences hors zone deviennent des cases au clavier.
- Une occurrence située dans une zone détectée n'a pas de focus propre : au clavier, elle suit la zone (dans les deux sens). À la
  souris, elle reste décochable seule.
- Reste à la souris : tracer un rectangle. Une section accessibilité (RGAA) est ajoutée au dossier du pilote (§2, DSI) : aucun audit
  n'a été fait, la décision (audit, ou dérogation avec poste adapté) revient à la DSI.

**4. Test du JavaScript versionné.**
- `benchmarks/e2e/web_review_page.sh` rend les vraies pages (`render_review_pages.py`, image `app`), puis `web_review_page.mjs` les
  exécute dans le Chromium de l'image Playwright déjà épinglée par l'extension.
- Le pilotage passe par le protocole DevTools, avec le `WebSocket` intégré à Node : aucune dépendance. Le serveur est simulé au niveau
  du réseau.
- 37 vérifications (termes, erreur 500 et révision conservée, objets, clavier, page PDF).
- Vérifié une fois en échec : sur le code d'avant les corrections clavier, les 14 vérifications clavier échouent et les autres passent.
  Sur le code final : 0 échec.

**Dossier du pilote.** Aucun chiffre de détection n'y est présenté comme une garantie. §6 et §8 précisent qu'ils sont mesurés sur un
corpus synthétique ayant servi à régler les règles, et que le taux sur des documents réels est inconnu.

**Suites rejouées (concernées seulement), observé :**
- serveur : 352 tests concernés réussis (termes, API documents, objets, unités, zones, disponibilité, plafonds, hygiène, liens) ;
- `web_review_page.sh` : 37/37 ;
- `e2e_documents_api.py terms` sur la pile, image finale `obfusk8-local:mm-5` : 0 échec ; termes absents des journaux ;
- extension : `check` 225/225, `browser` (onglet Documents) 18/18, avec le clavier ;
- ruff et mypy propres sur le code touché ; `main.py` a le même nombre d'avertissements qu'avant le lot.

