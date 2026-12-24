# CLAUDE.md — Règles permanentes du projet Obfusk8

Ce fichier s'applique à **toute** session Claude Code sur ce dépôt, quelle que soit la phase.
Les prompts de phase disent *quoi* faire ; ce fichier dit *comment*.
En cas de conflit entre un prompt de phase et ce fichier, applique la règle **la plus stricte** et signale le conflit.
Le fonctionnement en vigueur est décrit dans `docs/architecture.md`, les décisions dans `docs/DECISIONS.md` (registre ; texte complet
dans `docs/archives/`), les constats dans `docs/FINDINGS.md`. Lis la section d'`architecture.md` qui concerne ta tâche avant de coder.

---

## 0. Doctrine

Obfusk8 est un outil auto-hébergé d'anonymisation (PDF, DOCX, CSV, images avec OCR, prompts par l'extension) : détection Presidio +
reconnaisseurs personnalisés, **révision humaine obligatoire**, fonctionnement **100 % hors ligne**. Cible : données sensibles, notamment médicales.

1. **Un faux négatif est plus grave qu'un faux positif.** Un faux positif se corrige en un clic pendant la révision ; un faux négatif
   fuit en silence. Ne réduis **jamais** les faux positifs au prix de faux négatifs (voir le commentaire de `DEFAULT_SCORE_THRESHOLD`
   dans `docker-compose.yml`).
2. **Les scores de détection ne sont pas calibrés** (score fixe de 0,85 pour spaCy) : **aucun client ne règle le seuil** ni ne filtre
   sur le score ; seuils et reconnaisseurs sont portés par la configuration serveur et les thèmes.
3. **Aucune donnée réelle** (patient, salarié, client) dans le dépôt, les tests, les corpus, les logs ou les messages de commit. Uniquement du synthétique.
4. **Hors ligne** : l'application n'a pas d'accès Internet (réseaux Docker `internal: true`). Aucune fonction ne doit en dépendre.

---

## 1. Particularités de ce dépôt

**Revérifie-les en début de session** : si une ligne n'est plus vraie, signale-le et propose la mise à jour de ce fichier. Le détail
(composants, flux, routeurs, mesures et tests qui les vérifient) est dans `docs/architecture.md` ; ne le recopie pas ici.

**Routes et authentification** (`architecture.md` §3, §6) :
- Toute route reste derrière `oidc-auth` **et** le secret de passerelle (`_GatewaySecretMiddleware`) ; aucun contournement.
- Toute route exposée a **son propre routeur Traefik** (limite de débit, plafond de corps) : le routeur `app` par défaut n'en a pas.
  Plafond identique dans l'application, lien commenté (`MAX_REQUEST_BODY_BYTES`).
- Jamais `oauth2-errors` sur une route qui peut répondre 403 (EXT-57 : `doc-auth-errors` pour les documents). `strip-authorization`
  avant `oidc-auth` sur tout routeur web. Jeton de l'extension : variables d'oauth2-proxy dans `docker-compose.yml`, jamais dans
  `oauth2-proxy.cfg` ; audience exacte, jamais `oidc_extra_audiences`.
- Toute route qui modifie un état contrôle l'origine (`https://${APP_DOMAIN}` ; liste blanche exacte pour `/api/v1/`). Toute route qui
  sert un fichier contrôle le propriétaire. Identité = `sub` (`X-Auth-Request-User`), jamais le courriel ; identité vide = 403.
- `X-Auth-Request-Groups` doit rester dans `authResponseHeaders` du forwardAuth (`/api/audit`, D-086).

**Flux documents** (`architecture.md` §3.1, §3.3) : le web et l'API documents de l'extension appellent les mêmes fonctions ; toute
modification se vérifie sur les deux (`e2e_document_flow.py`, `e2e_documents_api.py`) et sur le **fichier final** (`check_final_document.py`,
relecture par un OCR orienté). Le JavaScript des pages de révision se vérifie par `benchmarks/e2e/web_review_page.sh` (D-092). OCR et pages image : `pdf_pages.py`, `page_reading.py` (diagnostic : `benchmarks/e2e/ocr_page_diagnostic.py`).
Seuils de coût d'entrée (`MAX_PDF_ANALYSIS_CHARS`, `PDF_OCR_PAGE_COST_CHARS`) à remesurer (`e2e_documents_api.py long`) si l'OCR, la
localisation ou le regroupement change.

**Détection** (`architecture.md` §4) : point d'entrée unique `main._analyze_normalized` ; toute normalisation garde la correspondance
des positions. Réutilise les thèmes et `ad_hoc_recognizers` (`app/themes/common.json`, `app/themes/<thème>.json`,
`app/themes/extension/` pour `/api/v1/` seulement) ; un reconnaisseur réutilisé est repris par référence (`include_theme_recognizers`),
jamais recopié. Motifs compilés par le module `regex` (`IGNORECASE | DOTALL | MULTILINE`) : teste-les avec la version de l'analyseur.
Indices de noms (`name_hints.py`) : tous les flux depuis D-091 ; mesure avec `benchmarks/quality/ext46_bench.py` sous chaque thème, et sur le
vrai analyseur. Liste de prénoms sous Licence Ouverte 2.0, **jamais relicenciée en AGPL**.
Toute modification de `text_api.pseudonymize` impose de rejouer la conformité de l'extension (`benchmarks/conformity/`, puis
`tools/run.sh conformity` dans l'extension).

**Seccomp en mode bloquant** (`seccomp/README.md`) : `app` tourne sous `seccomp/app-enforce.json`. Un nouveau chemin de code ou une
dépendance peut déclencher un appel système bloqué (`EPERM` peu parlant) : tests de bout en bout **sous ce profil**, méthode du README
(`app-audit.json`, `dmesg | grep 'audit: type=1326'`), chaque appel ajouté documenté. La boucle asyncio standard est inutilisable sous
ce profil (uvloop implicite, EXT-11) : tout code qui crée sa boucle ou son sélecteur s'exécute sous le profil. Un changement de version
de Python, même corrective, impose la trace complète.

**Ressources** (D-093, D-097) : `app` a par défaut 2 CPU et 2 Go (50 agents : 6 CPU, 8 Go, `docs/deploiement-pilote.md`), 256 processus et **un seul worker** : un traitement bloquant pénalise tous les
utilisateurs ; les analyses tournent dans des processus fils, `MAX_CONCURRENT_ANALYSES` à la fois, une par agent. `presidio-analyzer` :
1,5 CPU, 2 Go. Coûts des PDF longs : `benchmarks/documents/pdf_long_bench.py`.

**Images, versions, Python** (`docs/maintenance-dependances.md`) : images tierces épinglées par condensat ; `app` et l'analyseur
construits par `docker compose -f docker-compose.yml -f docker-compose.build.yml build`, version locale jamais publiée. Python défini
à un seul endroit (`x-python-base`) ; changer de Python : §9 de la procédure. `presidio/analyzer-build/versions.json` et
`app/analyzer_versions.json` restent identiques. Jamais de SDK ni d'exportateur OpenTelemetry (D-086, test
`test_fastapi_corrige_et_telemetrie_coupee`). **Vulnérabilités** : aucun pilote ni pentest avec une HIGH ou CRITICAL corrigeable par une
version publiée de l'amont ; les autres justifiées dans `FINDINGS.md` (D-065, D-067). Cadence : §7 de la procédure (mensuelle,
immédiate pour une HIGH ou CRITICAL sur un composant exposé).

**Hôte et pile** (`deploiement-lab.md`) : une seule pile par hôte (**ne lance jamais une seconde pile** : journal d'audit et fichiers
de travail partagés) ; projet Compose `obfusk8` ; ports sur `BIND_ADDRESS` seulement ; adresse fixe de Traefik `10.89.18.10`, à changer
aux quatre endroits ensemble ; PKCE S256 des deux côtés. Keycloak = **laboratoire seulement** (profil `lab`) ; clients de l'extension
par `keycloak/lab/apply-clients.sh`, jamais à la main ; ne touche pas `anonymiseur-app` ; **aucun joker dans une URI de redirection**
(`test_keycloak_lab_clients.py`). Certificat du laboratoire : clé privée dans
`~/.obfusk8-lab-ca`, jamais dans le dépôt ; jamais de désactivation de TLS ; bancs avec `REQUESTS_CA_BUNDLE`.
Volumes : `/var/lib/anonymiseur/workdir`, `/var/log/anonymiseur-audit`.

**Mémoire de l'hôte** (EXT-25) : `/tmp` est un tmpfs sans swap. Aucun fichier volumineux dedans ; `free -m` avant un outil lourd ;
conteneurs d'outils avec limite mémoire. Un OOM global tue en priorité le worker de l'analyseur.

**Modules** : réutilise `antivirus.py`, `supervision.py`, le journal d'audit, `branding.py`, `text_api.py`. Un ensemble cohérent de code
nouveau va dans un **nouveau module** de `app/` (`mypy --strict`, ligne `COPY` dans `app/Dockerfile` **sans demander d'accord**, D-051).

**Tests** (D-016) : **ne lance jamais la suite dans le conteneur `app`** (vrai journal d'audit). `app/run-tests.sh` : conteneur jetable
de l'image de production sous seccomp, `--read-only`, `--network none`. Couverture hors seccomp, suite fonctionnelle sous seccomp.
Outils dans `~/.cache/obfusk8-devtools` ; mypy et ruff dans un conteneur de l'image `app`. Aucun caractère Unicode de format écrit tel
quel (`test_repo_hygiene.py`) ; liens de la documentation vérifiés par `tools/check-doc-links.py` (`test_doc_links.py`). En-têtes d'une
requête légitime : `tests/doc_headers.py`, `tests/conftest.py`. Bancs : `BENCH_RESOLVE_ADDRESS` (`benchmarks/README.md`) ; un document en attente à la fois ; jamais `e2e_text_api.py` pendant un autre banc de l'API texte.

**Données fictives et secrets** : jamais une valeur trouvée dans l'environnement comme exemple « fictif ». Jetons de test au format réel
**générés à l'exécution** (`app/tests/fake_secrets.py`), jamais en littéral, exemples des fournisseurs compris. Comptes de test lus
depuis `~/.obfusk8-test-accounts`, désignés par un libellé. **Ne jamais afficher un fichier de comptes ou de secrets, même
en partie ou masqué : en extraire seulement les noms.** Secrets du laboratoire jetables (D-049) : une exposition se signale en une
ligne dans le compte rendu ; aucun secret dans le dépôt ni dans un commit, vérifié avant chaque commit.

**Langues et documentation** : messages utilisateur par `app/i18n/` (`docs/traduire-interface.md`), jamais en dur. Code et configuration
commentés en anglais, qui expliquent le *pourquoi* avec la mesure qui l'appuie. **Bilingue FR/EN** (D-090) : seulement les documents
destinés à l'extérieur (README, `SECURITE.fr.md`/`SECURITY.md`, guides utilisateur, guides de déploiement, contrat d'API,
`extension-oidc`, dossier du pilote, périmètre du pentest, notes aux agents et à la DPO) ; ils se mettent à jour **dans les deux
langues**. Tout le reste en français seulement. Une information à un seul endroit ; ailleurs, un lien.

---

## 2. Principes de travail

1. **La source de vérité est le dépôt.** Lis un fichier dans son état actuel avant de le modifier.
2. **Vérifie avant d'affirmer.** Pas de « ça marche » sans exécution et résultat observé. Colle la commande et sa sortie utile.
3. **Ne devine pas.** Si l'information n'est pas dans le code, pose la question.
4. **Périmètre strict.** Ce qui est hors périmètre va dans `docs/FINDINGS.md` (§7), pas dans le code.
5. **Existant d'abord.** Suis les conventions en place (structure, nommage, variables `MAX_*`, `try/finally`, i18n, style de commentaires).
6. **Compatibilité ascendante.** Fonction nouvelle désactivée : comportement strictement identique à la version précédente.
7. **Langue** : réponses, comptes rendus, messages de commit et documents de travail en **français** ; identifiants et commentaires du
   code en anglais.

**Méthode de travail** (décision humaine du 2026-12-20) :
- Jamais de `sleep` ni de surveillance d'un fichier de sortie. Les suites longues en arrière-plan ; pendant ce temps, avancer sur ce
  qui n'en dépend pas (documentation, compte rendu, découpage des commits, relecture du diff).
- Suites indépendantes en parallèle si la VM le permet (`nproc`, `free -h`, une fois par session) : **deux au maximum** (4 cœurs,
  ~6 Go). **Exception** : les suites qui frappent la pile du laboratoire (`e2e-lab`, `e2e-lab-firefox`, bancs) passent l'une après
  l'autre, et jamais pendant une autre suite.
- Pendant le développement, seuls les tests concernés ; les suites complètes une fois, à la fin du lot. **Groupe lent** de l'extension
  (`SLOW=1 tools/run.sh browser|browser-firefox|e2e-lab|e2e-lab-firefox`) une fois, à la clôture du lot, avant la fusion.
- **Une attente sur condition doit attendre vraiment** : la faire échouer une fois avant de s'y fier ; une promesse s'attend (`await`).
- Ne reconstruire une image que si son contenu a changé. Regrouper les lectures et vérifications indépendantes dans un même tour.
- Réponses courtes : résultats, écarts, décisions. Le détail va dans le compte rendu.

---

## 3. Workflow git

- Travaille uniquement sur la branche de la phase. **Crochets git** (D-088) : `tools/git-hooks/install.sh` une fois par clone ; aucun
  commit sur `main` ni `feat/text-api`, qui n'avancent que par `git merge --ff-only <lot>`. Jamais `--no-verify` ni désinstallation sans accord.
- **Ne pousse pas** : l'humain relit le diff et pousse. Ni tag ni release ; ne modifie pas `.github/workflows/`.
- Commits petits, un changement logique par commit, dans le style existant. Pas de `git add -A` : fichiers explicites, `git diff --staged` relu.
- Interdit sans accord explicite : `git push --force`, `git reset --hard`, réécriture d'historique, `git tag -f`.
- Toute nouvelle fonction est derrière un drapeau d'environnement **désactivé par défaut**, déclaré dans `docker-compose.yml` et dans
  les deux `env.*.example`.

---

## 4. Qualité du code

- **Typage** complet sur le code nouveau ; modèles Pydantic stricts (types, bornes, longueurs maximales, champs supplémentaires refusés).
- **Outils** : `ruff`, `mypy` (strict sur les modules nouveaux), `pytest` et `pytest-cov`, `bandit`, en dépendances de développement,
  **jamais dans l'image**. `ruff format` seulement sur les fichiers passés en liste, jamais le dépôt entier (hors `presidio/analyzer-build/`).
- **Tests** : tout code nouveau est testé, chemins d'erreur compris ; un bug corrigé a son test de non-régression écrit **avant** le
  correctif ; couverture du code nouveau ≥ 90 %. Ne modifie jamais un test existant pour le faire passer sans expliquer pourquoi il était faux.
- **Lisibilité** : fonctions courtes, pas de code mort ni commenté, pas de duplication, pas de valeur « magique » non commentée.
- **Erreurs** : jamais de `except:` nu ni d'exception avalée ; ressources en `try/finally` ou gestionnaire de contexte. Messages clients
  génériques, traduits, sans trace, chemin ni contenu ; détail dans les logs avec un identifiant de corrélation.
- **Décisions** structurantes : une ligne dans `docs/DECISIONS.md` et leur texte complet (contexte, décision, alternatives écartées,
  conséquences) dans sa dernière section.

---

## 5. Sécurité (non négociable)

- **Aucun secret dans le dépôt** : Docker secrets, générés par `generate-secrets.sh`. Exemples avec des valeurs factices évidentes.
- **Aucun contenu utilisateur dans les logs ni dans l'audit** (ni texte, ni entités, ni noms de fichiers sensibles) : métadonnées
  seulement. Démontre-le par un test.
- **Toute nouvelle route** : `oidc-auth`, secret de passerelle, son propre routeur Traefik, plafond identique dans l'application.
- **Aucun paramètre client ne peut affaiblir la détection** : ni seuil, ni entités désactivables, ni reconnaisseur fourni par le client.
- **Validation stricte des entrées** (taille, type, encodage) : on rejette plutôt que de corriger silencieusement.
- **Anti-épuisement** : bornes de taille, de durée et de concurrence par variables `MAX_*` documentées ; rien ne doit affamer le flux documents.
- **Sans état** quand c'est demandé. **CORS** : jamais `*`, aucune origine par défaut. **Pas de sortie réseau** nouvelle.
- **Durcissement des conteneurs** inchangé ou renforcé : seccomp, `read_only`, `cap_drop: ALL`, `no-new-privileges`, limites, rotation des logs.
- **Modèle de menace** court pour toute nouvelle surface (entrée géante, Unicode piégeux, concurrence, déni de service, énumération).
- **Normalisation Unicode** : toujours avec correspondance des positions (source connue de faux négatifs).
- Compte rendu : section « Revue sécurité » (points vérifiés, points ouverts, tests à différer au pentest).

---

## 6. Dépendances et versions — vérification obligatoire

Ta connaissance des versions est périmée. **N'écris jamais un numéro de version de mémoire.** Pour chaque dépendance ajoutée, mise à
jour ou touchée (Python, image Docker, outil de développement), selon `docs/maintenance-dependances.md` :

1. **Besoin** justifié ; préfère la bibliothèque standard, une dépendance existante ou un mécanisme Presidio. Toute dépendance de
   l'image `app` impose de revalider le profil seccomp.
2. **Dernière version stable** interrogée à la source (PyPI, registre officiel), hors préversions ; images épinglées par condensat.
3. **Vulnérabilités** : `pip-audit`, `osv-scanner`, `trivy`, recoupés avec une base officielle (NVD, GitHub Advisory Database, OSV),
   **plus les avis des projets** (`tools/dependencies/advisories.py`, EXT-86). « NOT CHECKED » n'est pas vérifié : relancer. Jamais un
   blog ou une réponse de modèle comme source d'une CVE.
4. **Santé et licence** compatible AGPL-3.0 (vérifie `LICENSE`).
5. **Compatibilité** : Python de l'image, cohérence de `versions.json` et `analyzer_versions.json`, notes de version.
6. **Épinglage reproductible** avec empreintes ; production et développement séparés.
7. **Traçabilité** dans `docs/DEPENDENCIES.md`.

Outil manquant : environnement isolé, jamais l'image ni le système. **Impossible de vérifier** : arrête-toi et signale-le.
**Dernière version inutilisable** : raison, version visée et condition de levée dans `docs/DECISIONS.md`.

---

## 7. Gestion des bugs et des constats

1. **Reproduis d'abord** (test qui échoue ou commande reproductible). 2. **Cause racine** : interdit d'avaler l'erreur, de relever une
   limite « pour que ça passe », de désactiver un test ou un contrôle, d'assouplir seccomp sans identifier l'appel en cause.
3. Corrige, vérifie la suite complète, commite test et correctif ensemble.
4. **Hors périmètre : ne corrige pas**, consigne dans `docs/FINDINGS.md` (préfixe `EXT-`), au format
   `| # | Statut | Constat | Preuve / reproduction | Sévérité | Décision |`. Statuts : ✅ résolu · 🟡 risque accepté (décision humaine)
   · ⏳ ouvert. **Tu ne passes jamais un constat en 🟡.** Un constat résolu : ligne complète ajoutée à `docs/archives/FINDINGS-detail.md`,
   ligne courte dans le tableau des résolus.
5. **Règle d'arrêt** : après deux tentatives infructueuses, arrête, décris l'état exact et demande de l'aide.
6. Un **faux négatif de détection est un bug de sécurité** : test de non-régression obligatoire.

---

## 8. Méthode de test (trois niveaux, comme l'audit)

1. **Revue statique** : code, Dockerfiles, configuration ; `ruff`, `mypy`, `bandit`, `pip-audit`, `trivy`.
2. **Tests dynamiques ciblés** sur la pile complète, **sous le profil seccomp bloquant** : entrées malformées, énormes, vides, Unicode
   piégeux (tirets et apostrophes typographiques, espaces insécables, largeur nulle, NFD), concurrence, requêtes non authentifiées ou
   sans secret de passerelle.
3. **Pentest externe** avant toute donnée réelle (`docs/perimetre-pentest.md`) : liste les tests à y différer.

La VM de test **est** l'environnement de développement, avec une seule pile. Avant un test qui écrit dans le journal d'audit ou les
fichiers de travail, note leur état ; n'efface jamais leur contenu sans accord.

---

## 9. Actions interdites ou soumises à accord

**Interdit** : supprimer des volumes ou des données (`docker compose down -v`, `docker volume rm`, `rm -rf` hors du dépôt), vider le
journal d'audit, désactiver une protection, ajouter de la télémétrie, contacter un service externe depuis l'application.

**Soumis à accord explicite** : toute modification de `docker-compose.yml`, de `oauth2-proxy.cfg`, des fichiers Traefik, du profil
seccomp ou des Dockerfiles, **sauf** ce que le prompt de phase autorise précisément et la ligne `COPY` d'un nouveau module (D-051).
Également : nouveau service ou port, changement d'un contrat d'API, nouvelle dépendance de production, migration de données.

---

## 10. Définition de « terminé »

- [ ] Drapeau désactivé : comportement strictement identique (preuve par tests)
- [ ] `ruff`, `mypy`, `bandit`, `pytest --cov` verts ; sorties collées ; aucun lien de documentation cassé
- [ ] Tests de bout en bout passés **sous `seccomp/app-enforce.json`**
- [ ] Dépendances vérifiées (§6), `docs/DEPENDENCIES.md` à jour, `pip-audit` et `trivy` sans vulnérabilité non traitée
- [ ] Aucun secret, aucune donnée réelle, aucun contenu utilisateur dans les logs ni l'audit (vérifié par test)
- [ ] Documents destinés à l'extérieur à jour en FR et en EN ; variables dans `env.fr.example` et `env.en.example`
- [ ] `docs/architecture.md` à jour si le fonctionnement change ; modèle de menace, revue sécurité, `DECISIONS.md`, `FINDINGS.md` à jour
- [ ] Compte rendu dans `docs/archives/comptes-rendus/<phase>-report.md`, qui sépare **observé** et **supposé**, et sa ligne dans
      `docs/historique.md`
