# Compte rendu — phase « EXT-46 et nouveau travail » (serveur)

Date : 2026-12-18. Branche locale `feat/ext46` (depuis `feat/text-api`), rien n'est poussé. Extension : `docs/phase-ext46-report.md` du dépôt
`obfusk8-extension` (branche `feat/nouveau-travail`). Décision : D-064 (extension D-020).

## 1. Étape 0 — reprise

**Observé** : `feat/text-api` = `origin/feat/text-api` (46e76cb), arbre propre ; `app/run-tests.sh` 635 réussis sous seccomp ; extension
`check` 145/145, `browser` 56/56 ; ports exposés : 80 et 443 sur `192.168.1.35` seulement.

Adresse du dépôt proposée, **non exécutée** : `git remote set-url origin git@github.com:EpicFail20/Obfusk8.git`.

Veille des dépendances depuis le 2026-11-29 (PyPI et OSV à la source, trivy sur les sept images en service, `npm audit`) : HIGH
corrigeables sur des composants en service (analyseur `filelock` 4.0.12, GHSA-v4x8-3wr5-3wq8, classe `ReadWriteLock` non utilisée ;
bases Debian : glibc, OpenSSL, shadow ; Traefik 3.7.23, Keycloak 26.8.3 et docker-socket-proxy 0.6.0 disponibles ; oauth2-proxy 7.15.6
sans version corrigée en amont). **Arrêt**, puis **décision humaine : mises à jour reportées** (D-064 point 0). Rien n'a été appliqué.
Nouvelle image `app` : trivy identique à l'ancienne (93 HIGH/CRITICAL avant et après, aucune nouvelle) ; aucun paquet ajouté.

## 2. EXT-46 — étude (étape A) et résultat

**Méthode.** `benchmarks/quality/ext46_bench.py` mesure en processus le chemin exact de `/api/v1/text/analyze` (`main._text_api_deps`,
extension comprise) contre un analyseur jetable sur un réseau interne. Validé : il retrouve la référence de la pile à l'identique
(0,973, 27 valeurs exposées). Corpus dédié `build_ext46_corpus.py` (nouveau fichier ; corpus principal inchangé) : 552 noms en 8 formes,
14 tournures « conçues » et 8 tournures « libres » écrites sans la liste des indices, 111 mots pièges, 10 villes.

| Piste | Noms | Tournures conçues | Tournures libres | Pièges | Principal | Faux pos. principal | p95 (ms) |
|---|---|---|---|---|---|---|---|
| Départ | 305/552 | 193/360 | 112/192 | 5/111 | 0,973 | 132 | 16,5 |
| A — seconde analyse, tout en capitale | 483/552 | 312/360 | 171/192 | 14/111 | 0,976 | 197 | 33,3 |
| B — liste de prénoms | 448/552 | 290/360 | 158/192 | 13/111 | 0,973 | 132 | 17,2 |
| C — mots de contexte | 403/552 | 291/360 | 112/192 | 6/111 | 0,980 | 132 | 17,8 |
| E — prénom après un indice | 463/552 | 351/360 | 112/192 | 9/111 | 0,982 | 132 | 17,4 |
| **B+C+E (retenue)** | **515/552** | 356/360 | **159/192** | 18/111 | 0,989 (sans thème) | 132 | 18,4 |
| A+B+C+E | 528/552 | 357/360 | 171/192 | 21/111 | 0,992 | 197 | 34,2 |

Les majuscules étaient déjà couvertes (« JEAN DUPONT » : 46/48 au départ). Seuil de la liste (100 à 10 000 naissances) : sans effet sur ce
corpus. Le début de ligne comme indice : +11 noms, +8 pièges (écarté).

**Mise en œuvre** (D-064) : `app/name_hints.py` (mypy strict), donnée `app/name_hints_firstnames.txt` (INSEE, Licence Ouverte 2.0, 5 287
prénoms, `tools/firstnames/build_firstnames.py`, `DEPENDENCIES.md`), branchés dans `_analyze_normalized(..., name_hints_on=True)` par
l'API texte seulement ; `DETECTION_PIPELINE_VERSION` 2 et `name_hints.VERSION` dans `detection_config`.

**Deux défauts trouvés et corrigés pendant la phase** (test de non-régression écrit avant chaque correctif) :
1. coût quadratique de `recase` : 341 ms à 20 000 caractères, ramené à 12,8 ms (recherche dichotomique) ;
2. **régression sous le thème `medical`**, trouvée par le banc de la pile : l'indice « à » mettait en capitale « l'agence »,
   « à L'Agence de Rennes » était lu comme ORGANIZATION, type que ce thème exclut : 10 lieux détectés avant EXT-46 étaient exposés
   (0,979 sous `medical`). Correctif : un mot élidé n'est jamais mis en capitale. Le banc dédié mesure désormais le corpus principal sous
   chaque thème, avec la liste des valeurs exposées.

## 3. Avant / après (observé)

| Mesure | Avant | Après | Source |
|---|---|---|---|
| Corpus dédié, noms masqués | 305/552 (55 %) | **515/552 (93 %)** | `ext46-depart-…`, `ext46-correctif-elision-…` |
| Tournures libres | 112/192 | **159/192 (83 %)** | idem |
| Pièges touchés | 5/111 | 18/111 | idem |
| Corpus principal, pile, chaque thème | 0,973 (27 exposées) | **0,982 (18)** ; aucune valeur nouvellement exposée | `quality-20261129T094503`, `quality-20261218T111614` |
| Corpus principal, premier passage de la pile (avant le correctif de l'élision) | — | 0,989 sans thème, **0,979 sous `medical`** | `quality-20261218T104330` |
| Faux positifs (chevauchement), corpus principal | 132 | 132 | banc dédié |
| Corpus complémentaire (en processus) | 0,927 | 0,993 | banc dédié |
| Secrets, pile | 21/21, 0 faux | 21/21, 0 faux | `secrets-20261218T105757` |
| p95, prompt de 2 000 caractères, pile | 74,8 ms (2026-10-07) | 75,0 ms | `latency-20261218T112204` |
| p95 `analyze` 20 000 caractères, pile | 1 055,6 ms | 1 006,2 ms | idem |
| Suite `app/run-tests.sh` (seccomp) | 635 | **674** réussis | |

Les objectifs validés sont atteints : ≥ 90 % des noms, ≥ 80 % des tournures libres, aucune perte sur le principal ni sur les secrets.
**EXT-46 : ✅ pour l'API texte.**

## 4. Supposé ou non vérifié

- Le flux documents n'a pas les indices de noms (entrée de l'analyseur inchangée, vérifiée par test) ; ses bancs n'ont pas été rejoués.
- Le corpus dédié est écrit par la même session que les règles ; le jeu indépendant (D-038) reste absent. Les tournures libres limitent
  ce biais sans le supprimer.
- L'effet propre du filtre PROPN (EXT-18) avec B et C n'a pas été mesuré à part.
- Le corpus complémentaire n'a été mesuré qu'en processus et sans thème.
- Compatibilité de la Licence Ouverte 2.0 avec l'AGPL-3.0 : licence permissive (mention de la source), à confirmer par l'humain.
- Seccomp : le nouveau module lit un fichier au démarrage (`open`, déjà permis) ; l'application a démarré et répondu sous
  `app-enforce.json` (suite et pile), aucune trace `type=1326` vue (`dmesg` lu sans privilège : 0 ligne).

## 5. Laboratoire

L'image `app` du laboratoire a été **reconstruite depuis le Dockerfile et redéployée** (`docker compose … build app`, `up -d app`) pour les
bancs de la pile. Retour arrière : l'image d'avant est étiquetée `obfusk8-app:avant-ext46`
(`docker tag obfusk8-app:avant-ext46 ghcr.io/epicfail20/obfusk8-app:0.2.0-dev && docker compose up -d app`). Image de travail
`obfusk8-app:ext46` : à supprimer quand vous le souhaitez.

## 6. Procédure de test manuel

1. Serveur : déjà à jour au laboratoire. Pour le refaire : `git switch feat/ext46`, puis
   `docker compose -f docker-compose.yml -f docker-compose.build.yml build app && docker compose up -d app`.
2. Extension : dans `~/obfusk8-extension`, `git switch feat/nouveau-travail && tools/run.sh build-lab oidc`, puis copier `dist/lab-oidc`
   dans `~/obfusk8-ext-lab` sur votre poste et recharger l'extension (chrome://extensions).
3. Phrases à analyser (synthétiques), toutes doivent masquer le nom :
   - « bonjour je suis francois, j'ai 42 ans » ; « salut, tu peux relancer jean dupont pour demain ? » ;
   - « mme garnier nathan a rappelé » ; « merci chloé da silva pour ton aide » ; « JEAN DUPONT sort demain » ;
   - « équipe de nuit :\n- jérôme\n- inès » ; « on a vu helene lefevre hier en consultation ».
4. Pièges (rien ne doit être détecté) : « la tension est normale, pas de fièvre » ; « rendez-vous à la mairie lundi » ;
   « je suis fatigué, j'ai mal dormi » ; « je suis infirmière aux urgences » ; « équipe de nuit :\n- infirmière\n- aide-soignant » ;
   « le médecin traitant a renouvelé l'ordonnance ».
4 bis. Mots de fonction (D-065) : le nom est détecté, **jamais** le mot de fonction (résultats observés sur l'analyseur, 2026-12-18) :
   - « l'infirmière a vu marie dupont » → « vu marie dupont » (le « vu » voisin est pris avec le nom, propagation connue, à décocher) ;
   - « dis à l'interne que claire attend » → « claire » ; « merci infirmière claire pour la relève » → « claire » ;
   - « l'interne lucas martin est de garde cette nuit » → « lucas martin » ; « la cadre nathalie a validé le planning » → « nathalie » ;
   - « le kiné hugo a appelé pour le patient de la 12 » → « hugo » ; « l'aide-soignante a prévenu le docteur martin » → « martin » ;
   - « la sage-femme chloé da silva est arrivée » → « chloé da silva ».
   Notez quelques phrases à vous (synthétiques, jamais de vraies données) : elles formeront le jeu indépendant (D-038, D-065). Pièges connus et acceptés (détection à décocher) : « avec rose et menthe », « dis à pierre que
   la pierre est tombée » (le second « pierre » suit le premier par propagation).
5. Limites connues : « kowalski a appelé » (aucun indice, pas de prénom listé) et « rose a appelé ce matin » (prénom seul en tête)
   restent à la révision humaine.
6. Boutons de l'extension : voir son compte rendu (§ procédure).

## 7. Décisions qui vous reviennent

1. Confirmer la compatibilité de la Licence Ouverte 2.0 (donnée embarquée) avec l'AGPL-3.0.
2. Étendre les indices de noms au flux documents (après ses bancs) ou non.
3. Calendrier des mises à jour de sécurité reportées (D-064 point 0).
4. Diff proposé de `CLAUDE.md` (§1) ci-dessous, à relire avant application.

```diff
 **Extension** (phase 3) : …
+**Indices de noms de l'API texte** (EXT-46, D-064) : `app/name_hints.py` et `app/name_hints_firstnames.txt` (INSEE, Licence Ouverte 2.0,
+dérivée par `tools/firstnames/build_firstnames.py`, archive épinglée). API texte seulement (`name_hints_on`) ; le flux documents ne les a
+pas. Toute modification se mesure avec `benchmarks/quality/ext46_bench.py` (corpus dédié, corpus principal **sous chaque thème** avec la
+liste des valeurs exposées : un thème qui exclut un type peut défaire une remise en capitale).
```

## 8. Compte rendu complémentaire — décisions du 2026-12-18 (D-065)

### 8.1 Correction des mots de fonction (point 1)

**Observé avant correction** : « je suis infirmière aux urgences » et « - infirmière » mis en capitale par la piste C et lus PERSON
(piège e46-0545) ; « merci infirmière claire » donnait la personne « infirmière claire » (`cue_names`). Sur le vrai analyseur, en plus :
« le kiné hugo » donnait la PERSON « kiné hugo » **sans** que « kiné » soit mis en capitale (lecture du NER lui-même).

**Correctif** (`app/name_hints.py`, règles des indices en version 2) :
- `ROLES` : 149 formes (soignants, médecins, internes et externes, médico-techniques, administratifs, patients ; masculin et féminin,
  singulier et pluriel, avec et sans accents) ajoutées aux mots outils : jamais mis en capitale, jamais pris pour un nom ni pour un nom
  de famille. Aucune n'est dans la liste de prénoms (test).
- Indices pour `cue_names` seulement (« l'infirmière claire » → « claire ») ; pas pour la piste C, pour ne pas mettre en capitale
  « traitant » ni « deux » (« le médecin traitant », « kiné deux fois »).
- `trim_roles` : un mot de fonction **tapé en minuscules** est retiré des bords d'une PERSON du NER ; une PERSON faite seulement de tels
  mots est retirée. Un mot de fonction avec capitale est gardé (« Mme Cadre » peut être un nom). API texte seulement (test du flux
  documents inchangé).

Tests écrits avant chaque correctif : 118 échecs puis 0 (mots de fonction), 5 échecs puis 0 (rognage). Suite `app/run-tests.sh` sous
`seccomp/app-enforce.json` : **817 réussis** (674 avant). ruff sans erreur sur les fichiers touchés (`main.py` : 72 erreurs avant et après,
existant non reformaté) ; `mypy --strict` sans erreur sur `name_hints.py` ; bandit sans constat ; couverture de `name_hints.py` **100 %**.

### 8.2 Bancs rejoués (observé)

| Mesure | Avant D-065 | Après D-065 | Source |
|---|---|---|---|
| Corpus dédié, noms masqués | 515/552 | **515/552** (aucun nom nouvellement exposé) | `ext46-correctif-elision` → `ext46-mots-de-fonction-final` (en processus) |
| Prénom seul, minuscules / majuscules | 52/60 · 48/60 | 52/60 · 48/60 | idem (backlog, point 9) |
| Pièges touchés | 18/111 (16,2 %) | **17/111 (15,3 %)** : « infirmière » ne l'est plus, aucun nouveau | idem |
| Corpus principal, pile, chaque thème | 0,982 (18 exposées) | **0,983 (17)** ; aucune valeur nouvellement exposée ; garde-fou 0,953 | `quality-20261218T111614` → `quality-20261218T122835` |
| Valeur gagnée | — | q-0217 (liste de garde « Interne MOREL Inès, Cadre GUÉRIN Théo… ») : le rôle sert d'indice | banc en processus |
| Chevauchement P / R, principal | 0,885 / 0,984 | 0,888 / 0,984 (rappel strict 0,829 → 0,861 : noms mieux délimités) | pile |
| Faux positifs, principal (en processus) | 132 | 132 | banc dédié |
| Secrets, pile, chaque thème | 21/21, 0 faux | **21/21, 0 faux** | `secrets-20261218T121018` |
| p95, prompt de 2 000 caractères, pile | 75,0 ms | **76,6 ms** | `latency-20261218T112204` → `latency-20261218T123426` |
| p95 `analyze` 20 000 caractères, pile | 1 006,2 ms | 1 027,4 ms | idem |

Pile : image `app` reconstruite (`obfusk8-app:ext46-roles`, `sha256:0bc3e379…`) et redéployée sous le profil bloquant ; l'image d'avant la
phase reste `obfusk8-app:avant-ext46`. Journal d'audit : `audit.log` 370 → 376 lignes, `audit-extension.log` 2 430 → 4 698 (bancs),
rien d'effacé. Analyseur de mesure jetable sur un réseau interne dédié (`ext46-bench`), arrêté à la fin.

Sortie utile des phrases du test manuel sur l'analyseur (sans thème ; identique sous `medical`) :

```
l'infirmière a vu marie dupont                  => vu marie dupont (PERSON)
dis à l'interne que claire attend               => claire
merci infirmière claire pour la relève          => claire
je suis infirmière aux urgences                 => (rien)
équipe de nuit :\n- infirmière\n- aide-soignant => (rien)
le kiné hugo a appelé pour le patient de la 12  => hugo          (avant le rognage : « kiné hugo »)
la cadre nathalie a validé le planning          => nathalie
le médecin traitant a renouvelé l'ordonnance    => (rien)
```

### 8.3 Licence, flux documents, sécurité (points 2 à 4)

- Licence : `NOTICE` (FR/EN), README FR/EN (« Données tierces »), `DEPENDENCIES.md`, en-tête du fichier ; nom exact et date lus sur la
  page de l'INSEE le 2026-12-18 (« Fichier des prénoms », État civil, paru le 16/07/2026, aucune mise à jour ultérieure affichée) ;
  adresse de la licence donnée par l'API des licences de data.gouv.fr (`lov2`). Fichier régénéré depuis l'archive épinglée : prénoms
  identiques. Relecture juridique (D-045) : à faire.
- Flux documents : rien dans cette phase (`BACKLOG-detection.md` point 10).
- Sécurité : calendrier consigné (D-065 point 4). **Rien n'a été mis à jour ici** ; `govulncheck` sur oauth2-proxy est prévu dans le lot
  de maintenance (outil à installer dans un conteneur jetable, `CLAUDE.md` §6).

### 8.4 Supposé ou non vérifié

- La liste `ROLES` est écrite à la main ; un mot de fonction absent (« orthoptiste », abréviation locale) garde l'ancien comportement.
- Le rognage suppose qu'un mot de fonction en minuscules n'est jamais un nom de famille tapé en minuscules (« dupont cadre ») ; non mesuré,
  aucun cas dans les corpus.
- « vu marie dupont » : le mot voisin d'un prénom listé est mis en capitale avec lui (règle B existante) ; faux positif décochable.

### 8.5 Revue sécurité

Vérifié : aucun contenu utilisateur dans les logs (aucun log ajouté) ; positions conservées (`trim_roles` ne fait que réduire une zone
sur des frontières de mots du texte analysé, test) ; coût linéaire (test existant de 20 000 caractères vert) ; aucun paramètre client ;
flux documents inchangé (test). Ouvert : jeu indépendant (D-038). À différer au pentest : rien de nouveau (aucune route, aucune surface).

### 8.6 Diffs proposés de `CLAUDE.md` (non appliqués)

Serveur (`CLAUDE.md` §1, remplace le diff du § 7) :

```diff
 **Extension** (phase 3) : …
+**Indices de noms de l'API texte** (EXT-46, D-064, D-065) : `app/name_hints.py` et `app/name_hints_firstnames.txt` (INSEE, **Licence
+Ouverte 2.0, jamais relicenciée en AGPL** : `NOTICE`, README, en-tête ; dérivée par `tools/firstnames/build_firstnames.py`, archive
+épinglée). API texte seulement (`name_hints_on`) ; le flux documents ne les a pas (lot ultérieur, après ses bancs). Mots de fonction
+hospitaliers (`ROLES`) : jamais en capitale ni dans une PERSON, mais indices. Toute modification se mesure avec
+`benchmarks/quality/ext46_bench.py` (corpus dédié et pièges, corpus principal **sous chaque thème** avec la liste des valeurs exposées)
+et se vérifie sur le vrai analyseur : le NER peut inclure un mot que les règles ne touchent pas (« kiné Hugo »).
+**Vulnérabilités** (D-065) : aucun pilote ni pentest avec une vulnérabilité HIGH ou CRITICAL corrigeable ; les non corrigeables sont
+listées avec leur justification. Un lot de maintenance passe avant toute nouvelle fonctionnalité quand il est en attente.
```

Extension (`CLAUDE.md`, en plus du diff de son compte rendu, § 5) :

```diff
+**Empreinte de détection** (D-021) : un changement des indices de noms du serveur change `detection_config` sans changer
+`text_api.pseudonymize` ; seul un changement de `pseudonymize` impose de rejouer la conformité.
```
