# Décisions structurantes

Format : contexte, décision, alternatives écartées, conséquences. Statuts : **proposée** (en attente de validation humaine),
**validée** (date et validation humaine), **ouverte** (non tranchée). Les décisions de la phase 1 portent sur l'API texte de l'extension
(`docs/api-extension.md`).

---

## D-001 — Préfixe versionné `/api/v1/` — validée (2026-10-02, validation humaine de l'étape B)

- **Contexte** : les routes existantes suivent le style `/api/<verbe>` sans version. L'extension sera publiée et mise à jour indépendamment du serveur ;
  elle doit détecter une incompatibilité.
- **Décision** : `/api/v1/version`, `/api/v1/text/analyze`, `/api/v1/text/pseudonymize`. `api_version` (majeure.mineure) dans `/version` :
  la mineure augmente pour un ajout compatible (champ de réponse facultatif), la majeure change le préfixe d'URL.
- **Alternatives écartées** : `/api/text/analyze` (style existant) — pas de moyen propre de faire coexister deux versions ; version dans un en-tête —
  invisible dans les journaux Traefik et plus fragile à router.
- **Conséquences** : un seul routeur Traefik `PathPrefix(/api/v1/)` couvre toutes les routes de l'extension, y compris les futures.
  Aucune route existante ne commence par `/api/v1/` (vérifié dans `main.py`).

## D-002 — Positions en points de code et en unités UTF-16 — validée (2026-10-02, validation humaine de l'étape B)

- **Contexte** : Python indexe les chaînes en points de code ; JavaScript (l'extension) en unités UTF-16. Ils divergent dès qu'un caractère hors
  plan de base (émoji…) précède l'entité. Une position fausse côté client fait masquer le mauvais passage : faux négatif silencieux.
- **Décision** : renvoyer les deux (`start`/`end` et `start_utf16`/`end_utf16`), calculés sur la chaîne reçue.
- **Alternatives écartées** : points de code seuls (charge la conversion sur chaque client, source d'erreurs) ; paramètre client choisissant l'unité
  (inutilement complexe).
- **Conséquences** : coût de calcul linéaire négligeable ; tests dédiés avec émojis et formes NFD.

## D-003 — Pas de score dans les réponses — validée (2026-10-02, validation humaine de l'étape B)

- **Contexte** : doctrine §0.2, les scores ne sont pas calibrés (0,85 fixe pour spaCy). Un score exposé invite le client à filtrer.
- **Décision** : aucun score dans `analyze`.
- **Alternatives écartées** : renvoyer le score avec un avertissement dans la documentation — le risque d'usage est réel et le bénéfice nul pour l'extension.
- **Conséquences** : le diagnostic des scores reste possible dans les journaux serveur (types et scores, jamais le texte, comme aujourd'hui).

## D-004 — Marqueurs `⟦TYPE_N⟧`, fusion des chevauchements — validée (2026-10-02, format `⟦TYPE_N⟧` retenu)

- **Contexte** : les marqueurs doivent être non ambigus, ne pas apparaître naturellement dans un texte, et survivre à l'aller-retour par un modèle d'IA.
- **Décision** : `⟦` U+27E6 et `⟧` U+27E7, type d'entité en ASCII majuscule, numéro par type à partir de 1. Même valeur exacte, même marqueur.
  Numéro sauté si le marqueur existe déjà dans le texte reçu. Chevauchements fusionnés (union) ; type de l'entité la plus longue, puis `SECRET`,
  puis ordre alphabétique.
- **Alternatives écartées** : `<PERSON_1>` (balises HTML/XML et génériques de code), `[[PERSON_1]]` (syntaxe des liens MediaWiki),
  `{{PERSON_1}}` (gabarits Jinja/Mustache), jetons aléatoires (illisibles pour le modèle d'IA, qui perd le sens du prompt).
- **Conséquences** : le banc d'essai ne peut pas mesurer la survie au modèle d'IA (hors ligne) ; à vérifier par l'extension. Alternative de repli
  documentée si le format pose problème : `[[TYPE_N]]` avec la même règle de non-collision.

## D-005 — 503 (et non 502) quand Presidio est indisponible, sur les routes v1 — validée (2026-10-02, validation humaine de l'étape B)

- **Contexte** : le flux documents renvoie 502 avec un message codé en dur (EXT-17). Le prompt de phase demande 503.
- **Décision** : 503 et `Retry-After` sur les routes v1, message traduit ; le flux documents n'est pas modifié.
- **Conséquences** : deux codes différents pour la même panne selon le flux, documenté.

## D-006 — Plafond de corps propre aux routes v1, dérivé de `MAX_TEXT_CHARS` — validée (2026-10-02, validation humaine de l'étape B)

- **Contexte** : `MAX_REQUEST_BODY_BYTES` (27 Mio) est global. Le lever ou l'abaisser changerait le flux documents. De plus, une exception levée depuis
  `receive` est convertie en 400 par le middleware de `branding.py` (EXT-22).
- **Décision** : les routes v1 lisent elles-mêmes le flux du corps, avec un contrôle préalable de `Content-Length` et un arrêt dès que
  `12 × MAX_TEXT_CHARS + 4096` octets sont dépassés ; 413 levé dans le code de la route, pas dans `receive`. Même valeur en bordure (Traefik).
- **Alternatives écartées** : variable `MAX_TEXT_BODY_BYTES` séparée (deux réglages à garder cohérents au lieu d'un) ; limite par préfixe dans
  `_RequestBodyLimitMiddleware` (modifie un composant partagé et hérite d'EXT-22).
- **Conséquences** : le label Traefik doit être recalculé si `MAX_TEXT_CHARS` change (commentaire à côté).

## D-007 — Journal d'audit séparé `audit-extension.log` — validée (2026-10-02, réponse humaine à l'étape A)

- **Contexte** : la rotation de `audit.log` (10 Mio × 10) évincerait l'historique des documents si chaque prompt y écrivait une ligne.
- **Décision** : second `RotatingFileHandler` dans `/data/audit/`, même format JSON, rotation indépendante. Pas de changement de volume ni de Compose.
- **Conséquences** : `GET /api/audit` ne montre pas les événements de prompts (consultation sur l'hôte) ; une route de consultation dédiée est hors
  périmètre (prompt de phase).

## D-008 — Limitation de débit par utilisateur (`X-Auth-Request-User`) — validée (2026-10-02, validation humaine de l'étape B)

- **Contexte** : la clé par IP pénalise les utilisateurs derrière un même NAT ou proxy d'entreprise.
- **Vérifié** (Traefik 3.7, documentation et code source) : `sourceCriterion.requestHeaderName` existe ; `forwardAuth` supprime puis repose les
  `authResponseHeaders` (`pkg/middlewares/auth/forward.go`, boucle sur `fa.authResponseHeaders` : `req.Header.Del` puis copie) ; un en-tête absent
  donne la clé vide (`vulcand/oxy` `makeHeaderExtractor` : `req.Header.Get`), sans erreur.
- **Décision** : `text-ratelimit` après `oidc-auth`, clé `X-Auth-Request-User`.
- **Alternatives écartées** : IP (NAT) ; `X-Auth-Request-Email` (peut manquer si le jeton n'a pas d'adresse ; supposé, à vérifier) ;
  limitation applicative par utilisateur (état en mémoire supplémentaire, redondant avec Traefik).
- **Conséquences** : stockage en mémoire de Traefik (une seule instance, pas de Redis) ; vérification de bout en bout à l'étape F.

## D-009 — Analyse du corps dans la route, sans le 422 par défaut de FastAPI — validée (2026-10-02, validation humaine de l'étape B)

- **Contexte** : le 422 par défaut de FastAPI renvoie un champ `input` qui recopie la valeur fautive, donc potentiellement le prompt.
  Remplacer le gestionnaire global modifierait aussi le flux documents.
- **Décision** : les routes v1 lisent le corps brut (D-006), le valident par `model_validate_json`, et convertissent les erreurs en messages
  génériques traduits (400 pour JSON invalide, 422 sinon).
- **Conséquences** : la documentation OpenAPI automatique ne décrit pas le corps ; le contrat de référence est `docs/api-extension.md`.

## D-010 — Authentification de l'extension : options pour la phase suivante — option 1 retenue pour la phase 2 (D-020) ; options 2 et 3 ouvertes (début de phase 3)

- **Contexte** : `oauth2-errors` transforme le 401 en 302 vers la connexion. Une extension qui attend du JSON ne sait pas traiter cette redirection.
- **Options** :
  1. **Routeur `/api/v1/` sans `oauth2-errors`** : 401 brut au lieu de 302. Simple, aucun changement d'oauth2-proxy. L'extension doit alors ouvrir
     elle-même la page de connexion. Sécurité inchangée (`oidc-auth` toujours exigé).
  2. **Jetons Bearer acceptés par oauth2-proxy** (`skip_jwt_bearer_tokens`, `extra_jwt_issuers`) : l'extension obtient un jeton OIDC (PKCE) auprès
     du fournisseur d'identité. Conséquences : client OIDC public à déclarer dans Keycloak puis Entra ID ; vérification stricte de l'audience
     indispensable (sinon tout jeton du même émetteur serait accepté) ; durée de vie et révocation des jetons ; stockage du jeton dans l'extension.
  3. **Réutilisation du cookie de session du navigateur** (`host_permissions` de l'extension) : rien à changer côté serveur. Conséquences : session
     de 1 h (`cookie_expire`), renouvellement par une ouverture de page ; dépend de la politique de cookies du navigateur (`SameSite=Lax`,
     cookies tiers) ; mêlé à la session web de l'utilisateur.
  4. **Jetons d'API propres à Obfusk8** : gestion du cycle de vie (émission, révocation, stockage haché) à construire et à auditer. Écartée sauf besoin
     hors OIDC.
- **Recommandation** : 1 en complément de 3 pour un premier pilote ; 2 pour la production.

## D-011 — Révision humaine déléguée à l'extension — validée (2026-10-02, réponse humaine à l'étape A)

- **Contexte** : la doctrine rend la révision humaine obligatoire ; une API de pseudonymisation ne peut pas l'imposer.
- **Décision** : documenté dans le contrat. L'extension (phase ultérieure) affiche les détections et permet de corriger avant l'envoi.
- **Conséquences** : l'API renvoie des positions exploitables (D-002) pour cet affichage.

## D-012 — Propagation des valeurs exactes à tous les types (routes texte) — validée (2026-10-02, validation humaine de l'étape B)

- **Contexte** : le flux documents ne propage que PERSON et LOCATION (avec variantes de casse et d'ordre). Pour un prompt pseudonymisé,
  une autre occurrence non détectée d'une valeur déjà détectée (courriel, identifiant…) fuirait en clair à côté de son marqueur.
- **Proposition** : en plus de la propagation existante (réutilisée telle quelle), signaler toute autre occurrence exacte d'une valeur détectée,
  quel que soit son type, à partir de 3 caractères (même seuil que le flux documents).
- **Risque** : quelques faux positifs (une année répétée détectée une fois comme date). Conforme à la doctrine §0.1.
- **Validée** : recommandation retenue (frontières de mot, voir l'implémentation).

## D-013 — Source de `presidio_version` — validée (2026-10-02, validation humaine de l'étape B)

- **Contexte** : l'API REST de Presidio n'expose pas sa version (`/health` renvoie un texte fixe).
- **Options** : (a) variable d'environnement dans `docker-compose.yml`, à mettre à jour avec l'image (changement de Compose hors de la liste autorisée,
  accord requis ; risque de dérive) ; (b) `null` et `detection_config` seul ; (c) empreinte de `GET /recognizers?language=fr`, interrogée au premier appel
  (reflète les reconnaisseurs effectivement chargés, pas le numéro de version).
- **Décision** (recommandation retenue) : (c), exposée dans un champ distinct `analyzer_recognizers`, et `presidio_version: null` tant que (a) n'est pas autorisé.

## D-014 — Normalisation Unicode supplémentaire — validée (2026-10-04, décision humaine de l'étape A de la phase 2) ; mise en œuvre en phase 2, étape B

- **Contexte** : la normalisation actuelle (majuscules, tirets) conserve la longueur. Espaces insécables, caractères de largeur nulle, formes NFD et
  apostrophes typographiques peuvent causer des faux négatifs, mais une normalisation qui change la longueur exige une table de correspondance des positions.
- **Décision** : rien d'ajouté avant mesure ; le banc d'essai (étape E) quantifie chaque variante. Toute normalisation ajoutée conservera la correspondance
  des positions avec le texte reçu (`CLAUDE.md` §5) et sera testée.
- **Mesure (étape E, 2026-10-02)** : rappel en masquage par variante — largeur nulle 0,646, espaces insécables 0,789, NFD 0,810, chiffres
  espacés 0,846, contre 0,919 sans variante (`benchmarks/results/quality-20261002T091416.md`, EXT-26 à EXT-30).
- **Proposition pour la phase suivante (à valider)** : avant analyse, supprimer les caractères de format (largeur nulle, contrôles bidirectionnels),
  remplacer les espaces insécables par une espace et recomposer en NFC, **avec une table de correspondance** des positions vers le texte reçu ;
  appliquer au flux documents comme au flux texte (même fonction), tests de non-régression sur chaque variante du corpus.
- **Mise en œuvre (phase 2, étape B)** : `app/text_normalization.py`, module séparé (réponse Q2 du 2026-10-04, ligne `COPY` explicite dans
  `app/Dockerfile`). Caractères de format supprimés ; espaces spéciales (Zs) et contrôles hors tabulation et sauts de ligne (dont U+0000,
  EXT-38) remplacés par une espace ; séparateurs de ligne et de paragraphe remplacés par un saut de ligne ; ligatures U+FB00-FB06
  développées (observées dans les PDF à l'étape B) ; apostrophes typographiques ; recomposition NFC par grappe. Chaque caractère du résultat
  connaît son intervalle d'origine ; un intervalle détecté couvre les caractères supprimés entre son premier et son dernier caractère.
  Point d'entrée unique `main._analyze_normalized`, utilisé par le PDF, l'image, le DOCX, le CSV et, via `_detect_text_blocks`, l'API texte ;
  les normalisations existantes (majuscules, tirets) s'appliquent ensuite. Texte sans rien à normaliser : chemin identité, l'analyseur reçoit
  exactement le même texte qu'avant.
- **Alternatives écartées** : NFKC complète (change des chiffres, exposants et lettres compatibles au-delà du besoin mesuré, et rend la
  correspondance plus coûteuse) ; suppression des caractères de contrôle (U+0000 entre deux mots doit séparer les mots, EXT-38) ;
  normalisation par l'analyseur (positions perdues côté application).

## D-015 — Reconnaisseurs propres à l'API texte dans `app/themes/extension/` — validée (2026-10-02, validation humaine de l'étape B)

- **Contexte** : secrets (validé : fichier séparé) et couverture d'EXT-08 (carte bancaire, NIR ; validé : à couvrir). `_load_themes` charge tout
  `app/themes/*.json` comme thème sélectionnable ; un nouveau répertoire à la racine d'`app/` exigerait de modifier le Dockerfile (accord requis).
- **Décision** : sous-répertoire `app/themes/extension/` (non parcouru par le `glob` non récursif, copié par le `COPY themes/` existant). Reconnaisseurs
  ponctuels envoyés à Presidio par le mécanisme existant (`ad_hoc_recognizers`), ajoutés pour les seules routes texte, quel que soit le thème.
  Le flux documents reste strictement inchangé.
- **Conséquences** : EXT-08 et EXT-23 restent ouverts pour le flux documents (hors périmètre). **Phase 2** (réponse Q4 du 2026-10-04) : carte,
  NIR et courriel à domaine libre déplacés dans `app/themes/common.json`, appliqués à tous les flux ; `identifiers.json` supprimé ; le NIR reste
  repris par référence au thème médical (`include_theme_recognizers`, désormais aussi lu dans `common.json`) ; un même reconnaisseur commun et
  de thème n'est envoyé qu'une fois à Presidio.
- **Mise en œuvre (étape D)** : `secrets.json` (type `SECRET`) et `identifiers.json` (`CREDIT_CARD`, `FR_NIR`, `EMAIL_ADDRESS` à domaine libre).
  Le NIR est **repris par référence** au thème médical (`include_theme_recognizers`), pas recopié : une correction du thème s'applique ici aussi,
  et un nom introuvable fait échouer le démarrage. Numéro de carte : même motif que le `CreditCardRecognizer` de Presidio 2.2.364, **sans** contrôle
  de Luhn (impossible dans un reconnaisseur ponctuel) ; faux positifs acceptés (doctrine §0.1), score 0,6 pour garder une marge au-dessus de tout seuil.
  Chaque format de secret est sourcé dans le nom du motif. Les marqueurs sont écrits insensibles à la casse là où `main.py` normalise les mots en
  majuscules avant l'analyse (défaut trouvé par le banc d'essai de bout en bout, test de non-régression ajouté).

## D-016 — Tests exécutés dans un conteneur jetable sous le profil seccomp — validée (2026-10-02, validation humaine de l'étape B)

- **Contexte** : EXT-09, lancer `pytest` dans le conteneur de production écrit dans le vrai journal d'audit et le vrai répertoire de travail.
- **Décision** : pendant la phase, tests unitaires dans un conteneur jetable (image de production, `--security-opt seccomp=seccomp/app-enforce.json`,
  `--read-only`, `--network none`, `tmpfs` à la place des volumes). Outils de développement (ruff, mypy, bandit, pytest-cov, pip-audit) dans
  `app/requirements-dev.txt`, installés dans un environnement isolé, jamais dans l'image.
- **Conséquences** : la présence de `pytest` dans l'image (EXT-09) n'est pas corrigée dans cette phase.

## D-017 — Module `regex` de développement à la version de l'analyseur — validée par délégation (étape D, 2026-10-02)

- **Contexte** : Presidio compile les reconnaisseurs ponctuels avec le module `regex` (et non `re`), avec `IGNORECASE | DOTALL | MULTILINE`
  (vérifié dans `pattern_recognizer.py` de l'image `presidio-analyzer`). Tester les motifs avec `re` donnerait des résultats différents
  (quantificateurs possessifs, regards arrière de longueur variable).
- **Décision** : dépendance de **développement** `regex==2026.7.10`, la version présente dans l'image de l'analyseur, et non la dernière stable
  (2026.9.29) : la parité du moteur prime ici. Aucune vulnérabilité connue (OSV) pour 2026.7.10.
- **Condition de levée** : réaligner sur la version de l'analyseur à chaque reconstruction de son image.

## D-018 — Heuristiques des affectations de secrets — validée par délégation (étape D, 2026-10-02)

- **Contexte** : `password = valeur`, `"api_key": "valeur"`, `mot de passe : valeur` sont la forme la plus fréquente d'un secret dans un prompt,
  mais du code ordinaire contient les mêmes clés sans secret.
- **Décision** : seule la **valeur** est marquée ; clé non précédée d'une lettre ou d'un chiffre (`DB_PASSWORD`, `spring.datasource.password`) ;
  séparateur et valeur **sur la même ligne** ; exclusion des valeurs qui sont des références (`os.environ`, `process.env`, `${…}`, `{{…}}`, `<…>`),
  des littéraux (`true`, `false`, `null`…) et des expressions de code (valeur suivie de `(` ou `[`). Ces exclusions viennent des faux positifs
  mesurés de bout en bout (3 sur 30 textes au premier passage), chacun couvert par un test.
- **Risque accepté par construction** : une vraie valeur secrète qui commencerait par `$` ou serait suivie de `(` ne serait pas marquée par cette
  règle (elle peut l'être par une autre : préfixe de fournisseur, URI). Le corpus de l'étape E sert de contrôle indépendant.

---

# Phase 2 — serveur prêt pour un pilote

Décisions humaines du 2026-10-04 (validation de l'étape A et suite du projet). Celles qui concernent les phases suivantes sont
**consignées sans être implémentées**.

## D-019 — Un fil d'exécution unique pour tout usage de PyMuPDF — validée (décision humaine du 2026-10-04)

- **Contexte** : la documentation officielle de PyMuPDF indique « PyMuPDF does not support running on multiple threads - doing so may cause
  incorrect behaviour or even crash Python itself » (`recipes-multiprocessing`). Or `preview_image`, route synchrone, utilise déjà PyMuPDF dans
  le groupe de fils de Starlette, potentiellement en parallèle (EXT-34) ; et sortir le flux documents de la boucle d'événements (EXT-07) ajoute
  un second usage hors du fil principal.
- **Décision** : un seul fil d'exécution dédié exécute **tout** le traitement qui touche PyMuPDF (détection, finalisation et `preview_image`
  compris). Le débit reste celui d'aujourd'hui (un document à la fois), PyMuPDF n'est jamais utilisé par deux fils, et la boucle d'événements
  reste libre pour les autres requêtes (API texte, `/health`).
- **Alternatives écartées** : verrou global autour des appels PyMuPDF depuis le groupe de fils de Starlette (plusieurs fils différents
  utiliseraient PyMuPDF à tour de rôle, ce que la documentation ne garantit pas) ; plusieurs fils en parallèle (interdit par la documentation).
- **Reportée** : la piste **multiprocessus**, recommandée par la documentation de PyMuPDF pour paralléliser, est reportée à une phase ultérieure
  (coût mémoire avec 1 Go et un CPU, revalidation du profil seccomp).
- **Conséquences** : corrige EXT-34 ; la modification de `preview_image` est autorisée par cette décision.

## D-020 — Authentification de l'extension en phase 2 : 401 en texte brut — validée (décision humaine du 2026-10-04)

- **Contexte** : D-010, option 1. Mesuré à l'étape A : sans `oauth2-errors`, oauth2-proxy v7.15.4 répond `401`, `Content-Type: text/plain`,
  corps `Unauthorized\n`, quel que soit l'en-tête `Accept`, et Traefik v3.7.13 relaie cette réponse telle quelle (`forward.go`, branche non 2xx).
  Le prompt de phase demandait un 401 en JSON.
- **Décision** : le 401 en texte brut est accepté ; le client se fie **au code HTTP seul**. Seule l'option 1 de D-010 est mise en œuvre en phase 2 ;
  elle est nécessaire quelle que soit la suite. Le choix entre les options 2 et 3 de D-010 se fera au début de la phase 3.
- **Alternatives écartées** : middleware `errors` de Traefik vers un service ou une route qui fabrique du JSON — surface d'attaque ajoutée pour un
  gain cosmétique.
- **Conséquences** : contrat FR/EN mis à jour (étape F).

## D-021 — Priorité et ordre des phases — consignée (décision humaine du 2026-10-04)

La sécurité de l'application et du serveur est la **priorité absolue**. Ordre retenu :
1. phase 2 (en cours) : serveur prêt pour un pilote (détection, boucle d'événements, 401, mesures) ;
2. phase 2 bis : chaîne d'approvisionnement et durcissement des images (EXT-01, EXT-09, EXT-11, EXT-12, EXT-13, EXT-16, EXT-21, EXT-24, EXT-33) ;
3. phase 3 : extension de navigateur en panneau latéral, dépôt séparé ;
4. phase « mode forcé » : blocage des dépôts et collages directs sur les sites d'IA (D-024) ;
5. pentest externe avant toute donnée réelle.

Justification : l'extension ne vaut que ce que vaut la détection, et son contrat d'authentification doit être stable avant d'écrire le client.

## D-022 — Modèle de menace de l'extension — consignée (décision humaine du 2026-10-04)

On se protège de **l'erreur humaine** et d'un **contournement trop aisé** par l'utilisateur (sauter l'étape par habitude ou par commodité).
On ne prétend pas arrêter un initié déterminé : capture d'écran, téléphone ou poste personnel restent hors de portée d'une extension ; ce périmètre
relève des règles d'usage, du blocage réseau et de la formation. Tout choix de conception de l'extension se justifie par rapport à ce modèle.

## D-023 — Documents : l'extension redirige vers l'interface existante — consignée (décision humaine du 2026-10-04)

- **Décision** : l'extension ne traite **aucun** document. Son panneau ne gère que le texte (analyse, pseudonymisation, restauration locale).
  Pour un document, un bouton ouvre l'interface web obfusk8 existante dans un nouvel onglet, avec la même session ; l'utilisateur y dépose,
  révise, finalise et télécharge son fichier caviardé, puis le dépose lui-même dans l'IA.
- **Justification** : la révision humaine existante est éprouvée ; une seconde interface de révision doublerait les bugs et la maintenance.
- **Conséquence** : les corrections serveur de la phase 2 (EXT-07, EXT-34, EXT-35) bénéficient directement à ce parcours.

## D-024 — Mode forcé : contrôle des dépôts de fichiers par suivi des téléchargements — consignée (décision humaine du 2026-10-04)

- **Retenu** : l'extension observe les téléchargements du navigateur (API `chrome.downloads`). Un fichier caviardé téléchargé **depuis l'origine
  du serveur obfusk8** est noté localement (nom, taille, heure). Lors d'un dépôt sur un site d'IA, nom, taille et date de modification du fichier
  déposé sont comparés à cette liste : correspondance, le dépôt passe ; sinon il est bloqué et le panneau propose d'ouvrir obfusk8.
- **Justification** : décision **synchrone** (nom, taille et date lisibles immédiatement dans l'événement de dépôt) ; seuls les mauvais fichiers
  sont bloqués, les bons passent sans réinjection par script (fragile, refusée par certains sites) ; aucun registre côté serveur.
- **Écartés** : préfixe ou clé dans le nom non liée au contenu (un renommage le contourne) ; clé liée au contenu ou registre d'empreintes côté
  serveur (sûr, mais exige de lire le fichier : décision asynchrone, donc blocage puis réinjection fragile).
- **Option reportée** : double vérification par empreinte (premier dépôt bloqué, empreinte vérifiée et mémorisée, second dépôt accepté), si un usage
  exige une garantie plus forte.
- **À valider par un prototype** avant engagement, sur deux ou trois sites d'IA : interception synchrone du dépôt (glisser-déposer, sélection de
  fichier, collage), fiabilité de la date de modification du fichier téléchargé selon les systèmes, permission `downloads`.
- **Préparation en phase 2, sans implémentation** : relever comment la finalisation livre le fichier (URL, `Content-Disposition`, nom produit)
  et signaler ce qui rendrait le suivi fragile (compte rendu de phase).

## D-025 — Gestion des branches — consignée (décision humaine du 2026-10-04)

- `feat/pilote-serveur` reste **locale**, créée depuis `feat/text-api` ; aucun commit sur `feat/text-api` ni réécriture de son historique pendant la phase.
- Après validation de la phase 2, l'humain avance `feat/text-api` par `git merge --ff-only feat/pilote-serveur` et pousse `feat/text-api`.
- La fusion dans `main` se fera à la fin, en une fois ; les commits de `origin/main` absents de la branche (`ca3c50c`, licence AGPL-3.0 ;
  `7a7908e`, icône) y seront intégrés à ce moment, ce qui résoudra EXT-05. Ils ne sont pas intégrés avant.

## D-026 — Repli de localisation PDF par positions de caractères (EXT-35) et correction d'EXT-37 — validée (décision humaine du 2026-10-04)

- **Contexte** : EXT-35, mesuré à l'étape B (`benchmarks/results/pdf-localization-20261004T134306.md`) : un glyphe sans correspondance Unicode
  est extrait en U+0000, qui tronque la chaîne recherchée par `page.search_for` ; 6 noms partiellement exposés après caviardage. EXT-37 : une
  chaîne qui commence par U+0000 fait renvoyer `None` à `search_for`, d'où un plantage de la passe 2 et un PDF valide refusé.
- **Décision** : option R1. Quand `search_for` ne renvoie rien, ou laisse un caractère de la valeur non couvert, les rectangles manquants sont
  construits à partir des boîtes des caractères de la valeur (`get_text("rawdict")`, alignées sur `get_text()`), regroupées par ligne. Le
  comportement est inchangé quand `search_for` couvre toute la valeur. Ce qui reste non couvert après le repli (caractère sans boîte) reste
  signalé (avertissement, audit). EXT-37 corrigé : `None` traité comme une liste vide.
- **Alternatives écartées** : R2, découpage de la chaîne recherchée aux U+0000 (fragments courts trouvés ailleurs sur la page, une seule cause
  traitée) ; R3, caviardage de la ligne entière (masque bien plus que la valeur).

---

# Décisions sur le compte rendu de la phase 2 (décision humaine du 2026-10-05)

Consignées depuis `docs/phase-2-report.md` §12. Les points 2, 3, 4, 5, 6 et le contrôle d'identité du point 9 seront mis en œuvre dans une
**phase 2.1** (branche locale `feat/detection-2-1`, créée depuis `feat/text-api` après la poussée), pas avant l'accord humain.

## D-027 — Filtre PROPN (EXT-18) conservé à titre provisoire — décision humaine du 2026-10-05

- **Contexte** : mesuré en phase 2, aucun faux négatif imputable au filtre sur les corpus synthétiques, 90 faux positifs évités.
- **Décision** : filtre conservé à titre provisoire. Une variante « noms en minuscules » (style messagerie) est ajoutée au corpus de mesure et son
  effet est mesuré avec et sans filtre avant une décision définitive (le filtre rejette les entités sans jeton PROPN, ce que des noms en
  minuscules peuvent provoquer).

## D-028 — Détection des secrets étendue à tous les flux (EXT-42) — décision humaine du 2026-10-05, phase 2.1

- **Décision** : les reconnaisseurs de secrets s'appliquent aussi au flux documents, après mesure des faux positifs sur des documents.

## D-029 — Jonction des lignes d'un même bloc PDF pour l'analyse (EXT-41) — décision humaine du 2026-10-05, phase 2.1

- **Décision** : pour l'analyse, les sauts de ligne internes à un bloc sont joints. Le test vérifie **dans le PDF final** que chaque morceau de
  la valeur est caviardé sur chaque ligne.

## D-030 — `detection_config` inclut une version de la normalisation — décision humaine du 2026-10-05, phase 2.1

- **Décision** : l'empreinte de `/version` intègre une version de la normalisation ; contrat FR/EN mis à jour.

## D-031 — Type retenu lors d'un chevauchement — décision humaine du 2026-10-05, phase 2.1

- **Décision** : le type le plus spécifique selon un ordre de priorité fixe et documenté (NIR, IBAN, carte, téléphone…). La zone masquée reste
  **l'union** des détections : le choix du type ne réduit jamais le masquage.

## D-032 — Motif « titre ou fonction + Prénom Nom » (EXT-32) — décision humaine du 2026-10-05, phase 2.1

- **Décision** : reconnaisseur commun avec une liste adaptée au milieu hospitalier (Dr, Pr, Mme, M., IDE, AS, cadre, interne…), faux positifs mesurés.

## D-033 — Objectifs de latence en valeur absolue — décision humaine du 2026-10-05

- **Contexte** : écart de la phase 2 sur les petits prompts (+5 ms à 200 caractères, +11 ms à 1 000), accepté.
- **Décision** : désormais, objectifs de latence en valeur absolue : **p95 < 100 ms sous 2 000 caractères**.

## D-034 — Zone « Antécédents » disparue : écart accepté — décision humaine du 2026-10-05

- **Décision** : écart accepté (faux positif supprimé par la recomposition NFD), sous réserve de confirmer que c'est la seule zone disparue sur
  l'ensemble des documents de référence, avec l'image reconstruite depuis le Dockerfile.

## D-035 — Comptes sans courriel et identité obligatoire sur `/api/v1/` — décision humaine du 2026-10-05

- **Décision** : l'humain rend l'attribut email facultatif dans Keycloak et crée le compte de test ; la vérification est faite ensuite.
  Dans tous les cas, l'application refuse (**403**) toute requête `/api/v1/` dont l'identité `X-Auth-Request-User` est vide ou absente, avec
  test (phase 2.1).

## D-036 — Latence à plusieurs utilisateurs acceptée pour un pilote restreint — décision humaine du 2026-10-05

- **Décision** : acceptée ; un second worker de l'analyseur sera réévalué avec les métriques du pilote.

## D-037 — Masquage de la version d'oauth2-proxy (EXT-44) — décision humaine du 2026-10-05

- **Décision** : `footer = "-"` dans `oauth2-proxy/oauth2-proxy.cfg` (option documentée : « Use "-" to disable default footer. (Can be used to
  obfuscate the version) »), appliqué en phase 2.

## D-038 — Jeu de test indépendant (holdout) hors dépôt — décision humaine du 2026-10-05

- **Décision** : un corpus indépendant, `~/obfusk8-holdout.jsonl` (hors dépôt, même format que le corpus de qualité), est mesuré par le banc de
  qualité sans que son contenu soit jamais affiché ni lu en dehors du banc ; seuls des chiffres agrégés sont rapportés.
- **Conséquences** : le rapport de ce corpus ne contient ni identifiant d'invite, ni catégorie, ni texte.

## D-039 — Priorité au prototype sûr ; phase 2.1 annulée — décision humaine du 2026-10-05

- **Contexte** : la phase 2 a atteint ses objectifs de détection mesurés ; il reste des familles de faux négatifs connues (EXT-18, EXT-32,
  EXT-41, EXT-42, EXT-46…) dont chaque correction demande banc et arbitrage.
- **Décision** : la priorité du projet est un **prototype fonctionnel, bien conçu et sûr**. La qualité de détection devient de l'amélioration
  continue et n'est plus un préalable aux phases suivantes. La phase 2.1 est annulée : ses points de sécurité (D-035, EXT-39) passent en
  phase 2 bis, ses points de qualité au backlog `docs/BACKLOG-detection.md`. D-028 à D-032 restent valables et y sont reportées.
- **Conséquences** : la révision humaine obligatoire et un avertissement clair à l'utilisateur restent la protection contre les faux négatifs
  résiduels (doctrine §0.1 inchangée). Ordre des phases de D-021 : la phase 2 bis précède la phase 3.

## D-040 — Choix de l'étape A de la phase 2 bis — décision humaine du 2026-10-05

Recommandations de l'inventaire de l'étape A, toutes validées :

1. **Service `presidio-anonymizer` retiré** (EXT-20) : jamais appelé pour anonymiser ; il ne servait qu'au contrôle de santé, à une jauge et à
   un `depends_on`. Le contrôle de santé, la jauge pour ce service et `_anonymize_text` (code mort) sont retirés du code applicatif.
2. **Python 3.12** conservé pour `app` (3.12.15, maintenu en sécurité jusqu'en 2028, même série que l'image Presidio) ; 3.14 écarté pour
   éviter la revalidation du profil seccomp sur un nouvel interpréteur sans bénéfice de sécurité.
3. **Keycloak 26.0 → 26.8.0**, après sauvegarde du volume `keycloak-data` (migration de schéma irréversible) : 26.0.8 contient
   CVE-2026-18963 (prise de contrôle de compte sans authentification, corrigée en 26.7.2).
4. **oauth2-proxy v7.15.5** (correctifs GHSA-63jm-59jj-478j et GHSA-wr5q-7wxw-x568), **busybox 1.38.0**, actions GitHub aux dernières
   versions majeures (Node 24).
5. **Schéma d'étiquetage** : images tierces `nom:version@sha256:…` ; images construites `ghcr.io/epicfail20/obfusk8-<service>:X.Y.Z@sha256:…`
   une fois publiées, construction locale par `docker-compose.build.yml` (Compose refuse une étiquette de construction contenant un
   condensat : « build tag cannot contain a digest », observé) ; workflow : `X.Y.Z` et `sha-<commit>` sur une étiquette git `vX.Y.Z`, plus de
   `latest` ni de `main`. **Version de cette phase : `0.2.0-dev`, en local uniquement** (aucune publication, aucune étiquette git).
6. **IP fixe pour Traefik** sur le réseau `app-internal` (IPAM), pour restreindre `trusted_proxy_ip` d'oauth2-proxy à Traefik seul.
7. **`libgl1` retiré** de l'image `app` : chargé par aucun processus (observé dans `/proc/<pid>/maps`), il tire `mesa`, LLVM (qui lie la
   libxml2 du système) et les bibliothèques X11 ; retrait conditionné aux tests PDF et OCR sous seccomp.
8. **docker-socket-proxy v0.5.0** : vulnérabilités Alpine corrigeables (openssl, pcre2) sans nouvelle version amont ; pas d'image dérivée
   maison, surveillance de la publication amont.
9. **D-035** : 403 sur `/api/v1/` si `X-Auth-Request-User` **ou** `X-Auth-Request-Email` est absent ou vide (l'application identifie
   l'utilisateur par le courriel) ; le repli « inconnu » du flux documents est consigné (EXT-47), non corrigé.

## D-016 (mise à jour) — Tests montés dans un conteneur jetable de l'image de production — phase 2 bis, 2026-10-05

- **Contexte** : EXT-09 corrigé, l'image de production ne contient plus ni `pytest` ni les tests.
- **Décision** : `app/run-tests.sh` lance la suite dans un conteneur jetable de l'image de production, sous `seccomp/app-enforce.json`,
  `--read-only`, `--network none`, tmpfs à la place des volumes ; `app/tests` est monté en lecture seule dans `/app/tests` (on teste le
  **code de l'image**, pas celui du dépôt), les outils de `app/requirements-dev.txt` sont montés en lecture seule et ajoutés au
  `PYTHONPATH`. Le script échoue avant tout test si l'image contient `pytest` ou `/app/tests`.
- **Alternative écartée** : une étape `test` dans le Dockerfile (image de test dérivée) : un second artefact à construire et à garder
  cohérent, alors que le montage suffit.
- **Conséquences** : pour tester du code non encore construit, reconstruire l'image (`docker-compose.build.yml`) ou monter `app/` en
  entier (méthode de la phase 2).

## D-041 — Fin de la phase 2 bis — décision humaine du 2026-10-05

1. **API texte désactivée** jusqu'à la phase 3 : `ENABLE_EXTENSION_API=false` inscrit explicitement dans `.env` de la VM, pile redéployée
   (vérifié : `/api/v1/version` → 401 sans session, 404 avec session).
2. **Diff de `CLAUDE.md` §1** : relu par l'humain avant application.
3. **PKCE** : S256 côté oauth2-proxy (`code_challenge_method`) et exigé côté client Keycloak ; appliqué et vérifié de bout en bout (EXT-49).
4. **Dépendances de production en retard** : phase dédiée (phase 2 ter), sous seccomp ; seule la liste est préparée
   (`docs/phase-2-ter-dependances.md`).
5. **Version de l'API** : reste `1.0`. **Règle** : jusqu'à la première publication, le contrat évolue librement ; après la première
   publication, tout changement visible par un client (nouveau code d'erreur, champ ajouté, retiré ou modifié, changement de sémantique)
   fait évoluer `api_version` (mineure si compatible, majeure et nouveau préfixe `/api/v2/` sinon, D-001).
6. **Volumes** `obfusk8_keycloak-data` et `obfusk8-kc-export-src` : conservés ; l'humain copie d'abord la sauvegarde tar hors de la VM ;
   suppression seulement après sa confirmation explicite.
7. **Aucune publication avant le pentest** : pas d'étiquette `v0.2.0`. EXT-01 reste ouvert pour `app` et l'analyseur seulement.
8. **Validation** : l'humain fait le `git merge --ff-only` et le push.

## D-042 — Publication verrouillée — décision humaine du 2026-10-05

- **Contexte** : aucune publication d'image avant le pentest externe (D-041). La branche `main` du dépôt distant porte encore l'ancien workflow,
  qui publie `main` et `latest` à chaque push sur `main`.
- **Décision** : GitHub Actions est **désactivé** sur le dépôt (réglage fait par l'humain). En plus, les deux tâches du workflow déclarent
  l'environnement `publication` ; ses règles de protection se règlent dans *Settings → Environments → publication* : relecteur obligatoire
  (l'humain), déploiement limité aux étiquettes `v*.*.*` (*Deployment branches and tags → Selected branches and tags*), et
  *Prevent self-review* désactivé tant qu'un seul relecteur existe.
- **Conséquences** : même après réactivation des Actions, aucune image n'est poussée sans approbation explicite dans l'interface GitHub.
  Tant que l'environnement n'est pas créé, GitHub le crée sans protection au premier lancement : le créer **avant** de réactiver les Actions.
  Vérifié localement : `actionlint` 1.7.12, 0 constat.

## D-043 — Choix de l'étape A de la phase 2 ter — décision humaine du 2026-10-06

Inventaire : `docs/phase-2-ter-dependances.md` (2026-10-06).

1. **FastAPI reste en 0.141.1** (écart à la dernière version 0.142.2). Cause : 0.142.0 rend `opentelemetry-api` obligatoire (nouvelle
   dépendance de production) et active par défaut une télémétrie native, capable d'exporter en OTLP si `OTEL_EXPORTER_OTLP_ENDPOINT` est
   défini et le SDK présent (`fastapi/telemetry/_runtime.py`, lu dans la roue 0.142.2) ; 0.142 n'apporte aucun correctif de sécurité.
   **Conditions de levée** : un correctif de sécurité disponible seulement à partir de 0.142, ou OpenTelemetry redevenu facultatif.
   **Réexamen à chaque cycle de maintenance** (`docs/maintenance-dependances.md`). Le jour de la montée : télémétrie désactivée
   explicitement à la construction de `FastAPI(...)`, avec un test prouvant qu'aucune exportation n'a lieu.
2. **Analyseur** : gunicorn 26, filelock 4 et setuptools 84 acceptés (versions majeures de paquets).
3. **Verrou complet de l'analyseur** : ensemble installé déclaré avec empreintes, installé par `--require-hashes --no-deps` sur la base
   Presidio, comme `app/requirements.lock`.
4. **uvicorn sans en-têtes de proxy** : `--no-proxy-headers` ajouté à la commande de lancement de `app` (accord donné pour cette
   modification du Dockerfile), plus un test sur la configuration de confiance. `app` n'utilise pas l'adresse du client. Si elle devient
   nécessaire, **la seule configuration acceptable** est `forwarded_allow_ips` limité à l'adresse fixe de Traefik (`10.89.18.10`).
5. **Python inchangé dans cette phase** : l'analyseur reste en 3.12.13 (image Presidio), consigné en EXT-50 avec les vulnérabilités
   corrigées par 3.12.14 et 3.12.15 (python.org). Préparation de la phase suivante, sans modification : compatibilité des dépendances
   compilées avec 3.13, 3.14 et suivantes, dans le compte rendu. **Décision prise pour la phase suivante** : l'analyseur sera reconstruit
   sur une base Python épinglée, installée depuis le verrou complet, et les deux images passeront à la même version de Python.
6. **Ordre des lots** validé (base `app`, uvicorn, requests, analyseur service, analyseur détection, outils, images) ; analyseur en deux lots.
7. **Disque** : jamais `docker image prune -a` ni `docker system prune -a` (ils supprimeraient les images de retour arrière non utilisées) ;
   seules les images intermédiaires construites pendant la phase sont supprimées, par leur identifiant.

## D-044 — Décisions sur le compte rendu de la phase 2 ter — décision humaine du 2026-10-06

1. **`CLAUDE.md`** : diff relu par l'humain avant application (non appliqué par la session). Règle ajoutée au diff, pour **tout secret** et
   pas seulement les comptes de test : `~/.obfusk8-test-accounts` et tout fichier de secrets ne sont jamais affichés ni lus par une
   commande dont la sortie s'affiche ; ils sont chargés uniquement par un script qui ne journalise rien ; tout filtre de masquage est
   d'abord testé sur un faux fichier au même format (incident 1 du compte rendu de la phase 2 ter).
2. **Cadence de maintenance validée** : revue mensuelle ; vulnérabilité critique : analyse sous 24 h ouvrées, correctif sous 72 h.
   Source d'alerte : alertes de sécurité GitHub (Dependabot alerts), **sans** correctifs automatiques (pas de Dependabot security
   updates ni de version updates) ; leur couverture de nos fichiers de verrou est vérifiée, avec une autre source proposée à défaut
   (`docs/maintenance-dependances.md` §8).
3. **EXT-51** : corrigé dans une **courte phase dédiée**, avant la phase Python ; rien n'est commencé en phase 2 ter. Proposition préparée
   dans le compte rendu (§12) : quota de documents en attente par utilisateur, limitation de débit par utilisateur sur les routes de
   documents, annulation de ses propres documents en attente. **EXT-52** : vérifier qu'aucune mesure publiée des phases 1 à 2 ter n'a été
   faussée (fait : compte rendu §13).
4. **Mots de passe des comptes de test** : conservés, **risque accepté** (EXT-53, 🟡 par décision humaine) : comptes de laboratoire sans
   valeur, voués à disparaître. **Condition** : tous les comptes de test sont supprimés de Keycloak avant tout pilote ou tout environnement
   réel.
5. **Images `obfusk8-local:avant-2ter-*` et volume `obfusk8_keycloak-data-avant-2bis`** : supprimés **après** confirmation de l'humain que
   la pile fonctionne depuis la branche poussée.
6. **Validation** : l'humain fait le `git merge --ff-only` vers `feat/text-api` et le push.

## D-045 — Préparation du pilote — liste consignée le 2026-10-06 (décisions humaines à prendre, sauf mention)

### A. Exécution de D-044 point 5 (décision humaine du 2026-10-06)

- **Test manuel de l'humain réussi** : la pile fonctionne depuis la branche poussée.
- **Observé** : les images en service (`obfusk8-app:0.2.0-dev` `3e0b62ee…`, analyseur `b5cef6eb…`) ont été construites le 2026-10-06 à
  09:36, après passage sur `feat/text-api` (`0cec4c9`, état **2 bis**) ; `feat/dependances` (2 ter) n'est pas sur le dépôt distant
  (`git ls-remote origin` : `main` et `feat/text-api` seulement). La pile testée est donc celle de la 2 bis, comme les images `avant-2ter`.
- **Fait** : étiquettes `obfusk8-local:avant-2ter-*` supprimées (`docker rmi`) ; images libérées : app `58540012…` et analyseur `e07bd4f2…`
  (les cinq autres étiquettes partageaient l'image d'un service en service, simplement désétiquetée). `docker-compose.rollback-2ter.yml` ne
  fonctionne plus. Pile inchangée (6 conteneurs en service).
- **Non fait** : volume `obfusk8_keycloak-data-avant-2bis` (suppression de volume interdite à la session, `CLAUDE.md` §9 : à faire par
  l'humain) ; `~/.cache/obfusk8-devtools.avant-2ter` (hors dépôt) ; anciennes images `avant-2bis`, `obfusk8-app-local:phase2-*`,
  `ghcr.io/epicfail20/obfusk8-app:main` et `obfusk8-presidio-analyzer:latest` (locales, non demandées).

### B. Port 8080 de Keycloak publié sur toutes les interfaces (EXT-54, EXT-55)

- **Nécessité** : réelle pour la **connexion** tant que Keycloak sert de fournisseur d'identité : l'émetteur
  `http://keycloak.lab.local:8080/realms/lab` (`oauth2-proxy.cfg`, `KC_HOSTNAME`) doit être joint par le navigateur (redirection de
  connexion) et par oauth2-proxy (alias sur `app-internal`), avec la même URL. **Aucune nécessité** d'exposer la console d'administration
  ni le royaume `master` aux utilisateurs, ni d'écouter sur l'IPv6 globale.
- **Exposition réelle** (observée) : `0.0.0.0:8080` et `[::]:8080` ; console d'administration et `master` répondent 200 sur la boucle
  locale, l'adresse du LAN et l'adresse IPv6 globale de la VM, en HTTP, mode `start-dev`. Joignabilité depuis Internet : **non vérifiée**
  (pare-feu de la box et de Proxmox ; à tester par l'humain depuis une machine extérieure, par exemple une connexion mobile en IPv6).
- **Options** :
  1. **B1 — restreindre la publication** : `"192.168.1.35:8080:8080"` (IPv4 du LAN seulement). Changement minimal ; supprime l'IPv6
     globale ; laisse HTTP, la console sur tout le LAN et l'accès sortant (EXT-55) ; fige l'adresse de la VM dans Compose.
  2. **B2 — Keycloak derrière Traefik en HTTPS (recommandée pour le pilote si Keycloak reste le fournisseur)** : port 8080 retiré,
     Keycloak seulement sur `app-internal` (plus d'accès sortant), routeur Traefik dédié `Host(keycloak.lab.local)` avec limitation de débit
     et plafond de corps, `/admin` et `/realms/master` limités par liste d'IP (ou non routés), émetteur passé en `https://…` dans
     `oauth2-proxy.cfg` et `KC_HOSTNAME`, certificat couvrant ce nom, Keycloak en mode `start` (production) avec une vraie base. Plus de
     travail ; touche Compose, Traefik et oauth2-proxy (accord requis, `CLAUDE.md` §9) ; options exactes de Keycloak 26.8 à vérifier dans sa
     documentation, pas de mémoire.
  3. **B3 — pare-feu de l'hôte** : écarté seul : le chemin IPv6 passe par `INPUT`, le chemin IPv4 par `FORWARD`/`DOCKER-USER` ; deux jeux
     de règles hors du dépôt, faciles à perdre.
  4. **B4 — Entra ID pour le pilote** : Keycloak disparaît de la pile ; `app-internal` doit alors joindre Microsoft (avertissement du
     réseau dans `docker-compose.yml`) : réseau sortant dédié à oauth2-proxy à concevoir.
- **Recommandation** : B1 tout de suite pour le laboratoire (coupe l'IPv6 globale), puis B2 ou B4 avant le pilote. Rien n'est appliqué.

### C. Liste de préparation du pilote

Compilée depuis le dépôt (décisions, constats, comptes rendus) ; ordre proposé, à valider.

**Bloquants avant tout utilisateur pilote**

1. **Phase 2 ter validée** : `git merge --ff-only feat/dependances` vers `feat/text-api`, push, reconstruction des images depuis la branche
   poussée et nouveau test manuel (D-044 point 6 ; la pile actuelle est en 2 bis, voir A). *Mise à jour du 2026-10-07 : fait (2 ter
   fusionnée et poussée, `5873e0e`).*
2. **EXT-51** : phase dédiée (D-044 point 3, proposition du compte rendu 2 ter §12), avec **EXT-47** (403 pour une tâche sans identité).
   *Mise à jour du 2026-10-07 : traités dans la phase « disponibilité » (D-048, D-050, `docs/phase-disponibilite-report.md`), en attente du
   test manuel et de la fusion par l'humain ; risque résiduel EXT-59 (plusieurs comptes).*
3. **Exposition de Keycloak** : EXT-54 et EXT-55, choix B2 ou B4 ci-dessus. *Mise à jour du 2026-10-07 : sans objet pour le pilote
   (Keycloak réservé au laboratoire, D-046) ; en laboratoire, IPv6 fermée (D-047), plus d'accès sortant (EXT-55 résolu), console encore
   joignable en HTTP depuis le réseau local (EXT-54).*
4. **Fournisseur d'identité du pilote** (décision humaine du 2026-10-07, D-046) : brancher oauth2-proxy sur le fournisseur d'identité de
   l'établissement, avec un accès sortant dédié et limité à ce fournisseur ; PKCE S256 conservé (EXT-49).
5. **Comptes** : comptes de test supprimés de Keycloak (D-044 point 4, EXT-53) ; comptes pilotes nominatifs avec adresse de courriel
   vérifiée (EXT-43 : sans courriel, oauth2-proxy répond 500). *Mise à jour du 2026-10-07 : le pilote n'utilise pas Keycloak (D-046) ni
   aucun secret du laboratoire (point 16) ; les comptes pilotes sont ceux du fournisseur de l'établissement, avec courriel vérifié.*
6. **Données** : pentest externe avant toute donnée réelle (D-021, `CLAUDE.md` §8.3). Sans pentest, pilote sur données synthétiques
   seulement.
7. **Certificats TLS de Traefik** : nature (auto-signé ou non), noms couverts et échéance **non vérifiés** dans cette session.
   *Mise à jour du 2026-10-07 (phase 3, EXT-62) : vérifié ; Traefik servait son certificat par défaut, régénéré à chaque démarrage.
   Laboratoire : autorité restreinte à `.lab.local` (D-054 point 2). Pilote : certificat de l'établissement, à fournir.*

**À traiter avant le pilote, non bloquants pour un pilote restreint sur données synthétiques**

8. **Avertissement aux utilisateurs pilotes** : révision obligatoire et familles de faux négatifs connues (D-039 ; EXT-18, EXT-32,
   EXT-41, EXT-42, EXT-46).
9. **Sauvegardes et nettoyage** : sauvegarde de `keycloak-data-v26-8` et du journal d'audit ; suppression par l'humain des volumes
   `obfusk8_keycloak-data`, `obfusk8-kc-export-src` (D-041 point 6) et `obfusk8_keycloak-data-avant-2bis` après copie hors de la VM.
10. **Supervision** : destination syslog des alertes vérifiée ; métriques du pilote pour réévaluer un second worker de l'analyseur (D-036).
11. **Ressources de la VM** : remesurer EXT-25 sur la VM actuelle avant le pilote.
12. **Images construites** : pas de publication avant le pentest (D-041 point 7, EXT-01) ; le pilote tourne sur des images construites
    localement depuis une branche poussée, version et condensat notés.
13. **API texte** : reste désactivée (`ENABLE_EXTENSION_API=false`, D-041 point 1) sauf si le pilote inclut l'extension (phase 3).
14. **Licence** (EXT-05) : à régler avant toute distribution.
15. **GitHub Actions** : environnement `publication` créé avec ses protections avant toute réactivation (D-042).
16. **Secrets neufs** (D-049) : le pilote est une nouvelle installation avec des secrets générés pour lui ; aucun secret du
    laboratoire (passerelle, comptes de test, Keycloak, oauth2-proxy) n'est réutilisé.
17. **Dimensionner `MAX_PENDING_JOBS`** (D-051, EXT-59) selon le nombre d'utilisateurs du pilote, après mesure de la mémoire de `app` :
    les documents en attente de révision sont gardés en mémoire (original complet par document), limite du conteneur 1 Go.

**Bloquants pour la production** (ajouté le 2026-10-07, D-054)

18. **Option 2 de D-010 implémentée et testée** : l'extension s'authentifie par un jeton OIDC qui lui est propre (PKCE S256, client public
    déclaré chez le fournisseur d'identité, audience vérifiée strictement côté serveur). Le mode « session » (option 3) est réservé au
    laboratoire et au prototype ; la construction de production de l'extension le refuse.
    *Mise à jour du 2026-10-12 (phase « option 2 », D-057) : fait et prouvé au laboratoire (Keycloak), serveur et extension, vrai flux de
    bout en bout sans onglet obfusk8 ; jeton d'une autre application du même émetteur refusé. Reste : la configuration chez le
    fournisseur de l'établissement (inscriptions d'applications, `EXTENSION_OIDC_*`, `EXTENSION_REQUIRE_BEARER=true`) et le point
    d'identité sous Entra ID (EXT-68).*

**Extension sur les postes du pilote** (ajouté le 2026-10-12, décisions humaines sur la phase « ajustements » de l'extension)

19. **Bloquant pour tout déploiement de l'extension sur des postes partagés** : effacement automatique du travail en cours et de la
    correspondance au verrouillage de la session ou après une inactivité (`chrome.idle`, permission `idle` à justifier). Non implémenté :
    backlog de l'extension (`docs/BACKLOG.md`, EXT-E-12 de l'extension), où sont notés les faits vérifiés dans la documentation officielle
    (états `active`, `idle`, `locked` ; délai par défaut 60 s, minimum de 15 s fixé par le code source de Chromium). En attendant :
    durée de vie par défaut de 30 min (D-006 de l'extension) et rappel de « Tout effacer » en fin de tâche dans la formation des agents.
    *Mise à jour du 2026-10-12 (phase « option 2 ») : fait (D-014 de l'extension) : travail, correspondance et jeton effacés au
    verrouillage et après le délai d'inactivité (10 min, porté à 60 min par défaut par D-058), dans toutes les vues ; identifiants redemandés à la connexion suivante (`prompt=login`).
    Détection du verrouillage selon le système à vérifier au test manuel sur les postes du pilote (EXT-E-14 de l'extension).*
20. **Presse-papiers des postes du pilote** : désactiver par stratégie de groupe l'historique du presse-papiers et sa synchronisation
    entre appareils (le texte restauré copié depuis l'extension y resterait ; EXT-E-01 de l'extension, bouton de copie conservé avec
    son avertissement). Stratégies exactes à vérifier avec la DSI, non vérifiées ici.

**Option 2 de l'extension** (ajouté le 2026-10-12, D-057)

21. **Émetteur OIDC en HTTPS obligatoire** pour le pilote et la production : la construction de production de l'extension refuse un
    émetteur `http:` ; seule la construction de laboratoire l'accepte, pour les noms `.lab.local` (Keycloak du laboratoire en HTTP).
22. **Postes partagés sans verrouillage automatique** (ajouté le 2026-10-12, D-058) : raccourcir le délai d'inactivité de l'extension par
    stratégie gérée (`idleMinutes`, 60 min par défaut) ; le verrouillage du poste efface immédiatement.
23. **`prompt=login` selon le type de poste** (D-058) : évaluer avec la DSI un réglage par stratégie gérée (postes partagés : toujours ;
    postes personnels avec authentification unique : à discuter), la valeur sûre (`prompt=login`) restant le défaut. Non implémenté.
24. **Identité chez Entra ID** (EXT-68, D-058, à valider avec la DSI) : **cible**, une **seule inscription d'application** pour
    oauth2-proxy et l'API, pour que le `sub` soit le même dans les deux modes (configuration attendue : `docs/extension-oidc.md` §6) ;
    **repli** documenté, deux pseudonymes par agent, ré-identification couvrant les deux, quotas et limitations de débit comptés
    séparément.
25. **Journaux** (D-058) : durée de conservation des journaux (conteneurs, audit) à fixer avec la DPO ; validation par le RSSI que les
    journaux du fournisseur d'identité couvrent la traçabilité des connexions (le journal d'oauth2-proxy ne garde plus d'identifiant
    direct, EXT-67). Les journaux d'oauth2-proxy sont des **données à accès restreint et à conservation courte** : ils gardent les
    réclamations d'un jeton refusé (EXT-70, risque accepté, D-059).
26. **Renouvellement silencieux chez le fournisseur de l'établissement** (ajouté le 2026-10-13, D-060) : vérifier avec Entra ID, en
    HTTPS, que le jeton de l'extension se renouvelle sans ressaisie (`prompt=none` à travers la session du fournisseur) pendant toute la
    durée de la session, et noter la durée de vie des jetons et de la session imposée par la DSI.
27. **Verrouillage du poste sous Windows** (ajouté le 2026-10-13, D-060) : vérifier sur un poste du pilote, avec Edge, que le
    verrouillage (`Win + L`) est signalé à l'extension et efface immédiatement le travail et le jeton ; sous Linux il ne l'est pas
    (observé le 2026-10-13, extension EXT-E-14), seul le délai d'inactivité efface.

**Documents** (ajouté le 2026-12-19, D-069)

28. **Images insérées des pages texte d'un PDF** (tampons, étiquettes patient, photos) : aujourd'hui signalées à l'agent, jamais lues.
    Leur traitement (OCR de chaque image, ou de la page entière quand elle en porte) est **bloquant pour le pilote** (`BACKLOG-detection.md`
    point 11).
29. **Limite de temps réellement appliquée au traitement d'un document** (EXT-75) : traitement dans un processus interruptible, arrêté à
    `MAX_DETECTION_SECONDS`, en plus du refus à l'entrée par coût estimé. **Bloquant pour le pilote** ; passe finale.
30. **`ENABLE_DOCUMENTS_API`** : décision à la préparation du pilote ; `false` par défaut, `true` au laboratoire.
31. **Détection des visages et des éléments visuels** (ajouté le 2026-12-19, D-073) : obfusk8 ne détecte ni visages, ni signatures, ni
    tampons dans les images ; une image sans texte lisible n'est générée qu'après confirmation de l'agent. À discuter pour le pilote
    (backlog de détection, point 12).
32. **Postes partagés sous Firefox** (ajouté le 2026-12-20, D-074) : Firefox ne signale jamais le verrouillage du poste à l'extension ;
    l'effacement n'y a lieu qu'au délai d'inactivité (60 min par défaut). Sur les postes partagés sous Firefox : délai raccourci par
    stratégie (`idleMinutes`, policies.json `3rdparty`) **et** verrouillage automatique du poste.
33. **Distribution de l'extension pour Firefox en production** (ajouté le 2026-12-20, D-074) : prototype en Firefox ESR, paquet non
    signé installé par stratégie (rien n'est envoyé à Mozilla) ; la version stable de Firefox n'accepte qu'un paquet signé par
    Mozilla (signature « non listée » : le paquet est transmis à Mozilla). Choix selon le parc de l'établissement ; dans tous les cas,
    l'UUID est fixé par la stratégie et listé dans `EXTENSION_ALLOWED_ORIGINS` et chez le fournisseur d'identité.
34. **Documents caviardés bloqués sous Firefox en mode forcé** (ajouté le 2026-12-20, décision humaine ; extension D-029, EXT-E-20) :
    sous Firefox, la CSP de `gemini.google.com` et de `copilot.microsoft.com` (relevée le 2026-12-20, page d'accueil) empêche
    l'extension de lire un fichier pour le reconnaître : un document caviardé y est bloqué. Accepté pour le prototype ; **à régler avant
    le pilote** si l'établissement combine Firefox, mode forcé et Gemini ou Copilot (piste au backlog de l'extension).
35. **Autorisation d'un site retirée par l'agent** (ajouté le 2026-12-20, décision humaine ; extension EXT-E-24, 🟡) : vérifier sur un
    poste du pilote si l'installation forcée empêche l'agent de modifier l'accès aux sites sous Chrome et Edge ; sous Firefox (retrait
    toujours possible, signalé par badge et alerte), ce retrait et son rétablissement sont enregistrés par le journal des événements de
    sécurité (point 36).
36. **Journal des événements de sécurité de l'extension** (décision humaine de principe du 2026-12-20 ; extension D-027 point 2,
    jamais reporté ici jusqu'à ce jour) : **implémenté lors de la passe finale** du prototype. Il couvre les contournements en mode averti
    (« Continuer quand même »), le retrait et le rétablissement d'une autorisation d'hôte (EXT-E-24), les confirmations (image sans texte
    lisible, D-073) et les désactivations de contrôle. **La DPO fixe les modalités** : durée de conservation, accès, information des
    agents. Jamais de contenu (ni texte, ni nom de fichier).
    **Implémenté (passe finale, lot 4, D-081)** : `ENABLE_SECURITY_EVENTS`, `SECURITY_EVENTS_RETENTION_DAYS` (30 par défaut, à fixer par
    la DPO), note d'information proposée `docs/note-agents-evenements.md`. **Pour le pilote** : durée, accès, diffusion de la note.
37. **Rôles d'application sans licence Entra ID P1** (ajouté le 2026-12-22, D-089) : à vérifier **avec la DSI**, sur le tenant de
    l'établissement : attribution d'un rôle à un utilisateur sans P1, réclamation `roles` dans le jeton d'identité et le jeton d'accès.
    Le côté oauth2-proxy et `/api/audit` est vérifié au laboratoire avec Keycloak (D-089).
38. **Edge sur un poste joint seulement à Entra ID** (ajouté le 2026-12-22, D-089) : l'installation forcée hors boutique y est-elle
    acceptée ? La page d'`ExtensionInstallForcelist` d'Edge ne cite que le domaine Active Directory. À vérifier **au test d'Edge**.

## D-046 — Keycloak réservé au laboratoire — décision humaine du 2026-10-07

- **Contexte** : D-045 §B et §C point 4 laissaient ouvert le fournisseur d'identité du pilote (Keycloak en mode production ou Entra ID).
  Keycloak est aujourd'hui exposé sur toutes les interfaces en mode développement (EXT-54) et dispose d'un accès sortant (EXT-55).
- **Décision** : Keycloak est un composant de **laboratoire uniquement**. Le pilote et toute production utiliseront le **fournisseur
  d'identité de l'établissement**, branché sur oauth2-proxy.
- **Alternatives écartées** : Keycloak en mode production comme fournisseur du pilote (D-045 §B2 et §C point 4).
- **Conséquences, à traiter dans la prochaine phase** (rien n'est commencé) :
  1. Keycloak passe dans un profil Docker Compose `lab`, non démarré par défaut ;
  2. Keycloak ne dispose plus d'aucun accès sortant vers Internet ;
  3. la documentation FR/EN distingue clairement le déploiement de laboratoire (avec Keycloak) du déploiement réel (fournisseur d'identité
     externe), et avertit que le Keycloak de laboratoire tourne en mode développement et ne doit jamais servir en production.
- **D-045 §C point 4** remplacé en conséquence : « brancher oauth2-proxy sur le fournisseur d'identité de l'établissement, avec un accès
  sortant dédié et limité à ce fournisseur ».

## D-047 — Publication des ports sur une seule adresse — décision humaine du 2026-10-07

- **Contexte** : EXT-56 (et EXT-54) : Traefik (80, 443) et Keycloak (8080) publiés sur `0.0.0.0` et `[::]`, donc sur l'adresse IPv6
  publique de la VM ; console d'administration de Keycloak en HTTP. Défaut présent depuis l'état initial du dépôt.
- **Décision** : les trois ports sont publiés sur la seule adresse `BIND_ADDRESS` du `.env`. Valeur par défaut `127.0.0.1` dans
  `docker-compose.yml` et dans `env.fr.example` / `env.en.example` (sûre par défaut : accès depuis la VM seulement) ; adresse du réseau
  local à renseigner pour un accès depuis d'autres postes (laboratoire : `192.168.1.35`). Correspond à l'option B1 de D-045, étendue à
  Traefik et rendue paramétrable.
- **Alternatives écartées** : adresse codée en dur dans Compose (fige l'adresse de la VM, D-045 §B1) ; pare-feu de l'hôte seul (D-045 §B3) ;
  Keycloak derrière Traefik (D-045 §B2), sans objet depuis D-046 (Keycloak réservé au laboratoire).
- **Conséquences** :
  - sans `BIND_ADDRESS` dans `.env`, l'application n'est plus joignable que depuis la VM : la variable doit être ajoutée aux `.env`
    existants avant redéploiement (guides `deploiement-lab.md` / `deployment-lab.md` §4) ;
  - restent ouverts : HTTP et mode développement de Keycloak, console joignable depuis tout le réseau local (EXT-54), accès sortant de
    Keycloak (EXT-55) ; traités par les suites de D-046 ;
  - si le test depuis l'extérieur montre que l'exposition était effective, renouvellement des secrets à décider (mot de passe
    administrateur de Keycloak, secret du client OIDC, secret de cookie d'oauth2-proxy, secret de passerelle).

## D-048 — Décisions sur l'étape A de la phase « disponibilité » — décision humaine du 2026-10-07

1. **Lot 3 (Keycloak de laboratoire)** : conception validée. Keycloak seulement sur `app-internal` (plus d'accès sortant, EXT-55) ;
   Traefik relaie le port 8080 (point d'entrée dédié, publié sur `BIND_ADDRESS`, routeur défini par les labels de Keycloak) ; profil
   Compose `lab` ; `COMPOSE_PROFILES=lab` dans le `.env` du laboratoire. Essai préalable (Docker 29.8.1) : un conteneur attaché seulement à un
   réseau `internal: true` ne publie aucun port, d'où le relais. **Condition** : avec `KC_PROXY_HEADERS=xforwarded`, tester qu'un
   `X-Forwarded-For` envoyé par le client est remplacé par Traefik et ne parvient pas tel quel à Keycloak.
2. **Identifiant mal formé** : `/api/download` garde son 400 ; le 404 générique ne s'applique qu'à `/api/cancel`.
3. **Protection contre la falsification de requête** : vérification stricte d'`Origin` (à défaut `Referer`), égal à `https://${APP_DOMAIN}`, sur
   toutes les requêtes qui modifient un état : `/api/detect`, `/api/finalize`, `/api/cancel` ; en plus, en-tête `X-Obfusk8-Action` exigé pour
   `/api/cancel`. L'interface actuelle (formulaires) doit continuer de fonctionner, avec un test par route.
4. **Écart « onglet fermé »** (un utilisateur qui a quitté la page de révision ne connaît plus ses `job_id`) : accepté ; une page « mes documents
   en attente » va au backlog.
5. Rappel des décisions du prompt de phase : quota par utilisateur activé par défaut (`MAX_PENDING_JOBS_PER_USER=3`), annulation activée par
   défaut, 429 avec `Retry-After` pour le quota (503 conservé pour le plafond commun), limitation de débit par utilisateur (5/min, rafale 10)
   en plus de la limite par IP, EXT-47 refusé en 403.

## D-049 — Secrets du laboratoire jetables — décision humaine du 2026-10-07 (risque accepté 🟡)

- **Contexte** : trois expositions de secrets du laboratoire dans des sessions Claude Code, dont celle du secret de passerelle le
  2026-10-07 (recherche récursive dans `traefik/dynamic/` pendant l'étape A de la phase « disponibilité »). Régénération et règles
  d'interdiction de lecture (`.claude/settings.json`) proposées, puis abandonnées par cette décision.
- **Décision** (valable jusqu'à la fin du projet sur cette VM) : les secrets du laboratoire (secret de passerelle, comptes de test, Keycloak,
  oauth2-proxy) sont jetables : générés localement, jamais poussés, détruits avec la VM en fin de travail. Une exposition dans une session
  n'est plus un incident bloquant : elle est signalée en une ligne dans le compte rendu, sans arrêt ni proposition de régénération.
- **Exigence maintenue** : aucun secret dans le dépôt git ni dans un commit (vérification avant chaque commit).
- **Conséquences** : pas de régénération du secret de passerelle exposé le 2026-10-07 ; pas de `.claude/settings.json` ; dossier de leurres
  `leurre-claude/` supprimé (absent de tout commit : `git log --all -- leurre-claude` vide) ; D-045 §C point 16 : le pilote utilise des secrets
  neufs, jamais ceux du laboratoire.

## D-050 — Mise en œuvre de la phase « disponibilité » — décisions de la session du 2026-10-07 (à valider par l'humain)

1. **Code nouveau dans `main.py`**, pas dans un module séparé : un module de plus exigerait une ligne `COPY` dans `app/Dockerfile`,
   soumise à accord (`CLAUDE.md` §9) et non autorisée par le prompt de phase. Les fonctions nouvelles sont annotées ; les tests nouveaux
   passent `mypy --strict`. Proposition : `app/document_guard.py` si l'humain autorise la modification du Dockerfile.
2. **Ordre des contrôles** : `/api/detect` et `/api/finalize` vérifient l'origine puis l'identité **avant** tout traitement (FastAPI a
   déjà reçu le corps, borné par `MAX_REQUEST_BODY_BYTES`) ; `/api/cancel` : drapeau, origine, en-tête `X-Obfusk8-Action`, identité,
   format, propriété. Annulation désactivée : `StarletteHTTPException(404)`, réponse identique à une route absente (test). L'annulation ne
   passe pas par le fil documents (pas de PyMuPDF, ne doit pas attendre une longue détection).
3. **Quota** : place réservée sous `_PENDING_JOBS_LOCK` avant la détection et rendue en `finally` ; `Retry-After` = temps restant du plus
   ancien document de l'utilisateur + une période de balayage (60 s), au moins 1 s.
4. **`doc-auth-errors`** (EXT-57) : sur les routeurs de documents, la redirection vers la connexion ne porte plus que sur le 401 ;
   `oauth2-errors` (401-403) reste inchangé sur le routeur par défaut. Écarté : changer `oauth2-errors` lui-même (définition partagée, hors
   des labels de documents autorisés) ; retirer toute redirection des routes de documents (session expirée pendant une révision = page
   401 brute). Le routeur `app-cancel` n'a aucune redirection : l'interface l'appelle par `fetch`.
5. **Keycloak derrière Traefik** : `KC_PROXY_TRUSTED_ADDRESSES=10.89.18.10` en plus de `KC_PROXY_HEADERS=xforwarded` (sans elle, Keycloak
   fait confiance à ces en-têtes depuis toute adresse, documentation de Keycloak). Quatrième endroit où figure l'adresse fixe de Traefik
   (avec `ipam`, `ipv4_address` et `trusted_proxy_ips`). Limite de débit du routeur `keycloak` (300/min, rafale 300, par adresse) : une
   connexion scriptée coûte 2 requêtes (mesuré) ; le chargement de la console d'administration n'est **pas mesuré** (à vérifier au test
   manuel). Plafond de corps 10 Mio (import partiel de royaume, supposé suffisant).
6. **Client des bancs** : `BENCH_RESOLVE_ADDRESS` (la pile n'écoute plus sur 127.0.0.1 depuis D-047) ; la session porte l'`Origin` de
   l'application une fois connectée, jamais envoyée à Keycloak.

## D-051 — Décisions sur le compte rendu de la phase « disponibilité » — décision humaine du 2026-10-07

1. **D-050 validée**, y compris le correctif d'EXT-57 (`doc-auth-errors`).
2. **EXT-59 : risque accepté (🟡) pour le pilote** : comptes authentifiés et tracés. Ajouté à D-045 §C (point 17) : dimensionner
   `MAX_PENDING_JOBS` selon le nombre d'utilisateurs du pilote, après mesure de la mémoire de `app` (documents en attente en mémoire,
   limite 1 Go).
3. **EXT-54 : risque accepté (🟡)**, Keycloak étant réservé au laboratoire (D-046).
4. **EXT-58 corrigé** : README FR/EN cohérent avec le guide de déploiement (aucun secret dans `.env`), commit dédié (`f64adb9`).
5. **`CLAUDE.md`** : diff relu par l'humain avant application, avec une règle ajoutée : un nouveau module Python est autorisé, avec une
   ligne `COPY` explicite dans `app/Dockerfile`, sans demander d'accord ; plus de nouveau code dans `main.py` quand il forme un ensemble
   cohérent (lève la contrainte de D-050 point 1 pour les phases suivantes).
6. **Suite** : l'humain suit la procédure de test manuel (`docs/phase-disponibilite-report.md` §9), puis fait la fusion et le push.

## D-052 — Décisions sur l'étape A de la phase « Python » — décision humaine du 2026-10-07

Inventaire présenté en session (étape A) : image Presidio publiée reproduite sur notre base, Python 3.14.8 (python.org, 2026-09-30 ;
3.15 en version candidate, exclu par Presidio et la pile spaCy, `<3.15`), roues cp314 publiées pour toutes les dépendances compilées.

1. **Forme de l'image de l'analyseur validée** : Presidio installé comme distribution depuis la roue PyPI `presidio_analyzer-2.2.364`
   (empreinte dans le verrou ; ses 179 fichiers sont identiques au code de l'image publiée), fichiers du serveur (`app.py`,
   `logging.ini`, `entrypoint.sh`, licence MIT) copiés dans `presidio/analyzer-build/server/` (identiques à l'étiquette `2.2.364` de
   GitHub), configuration effective dans `/app/conf/`, `/app` appartenant à `root`. **Condition** : à chaque mise à jour de Presidio,
   ces fichiers sont recopiés depuis la nouvelle étiquette et comparés (`docs/maintenance-dependances.md`).
2. **Contrôle de santé en Python** (`urllib`), sans `curl`, mêmes délais que l'image amont.
3. **gunicorn ramené à la dernière 25.x** (25.3.0, PyPI 2026-03-27, aucun avis OSV au 2026-10-07) pour respecter la contrainte de
   Presidio (`gunicorn<26.0.0`, extra `server`) et garder un `pip check` strict, sans exception (EXT-60). **Condition** : `pip-audit`
   sans vulnérabilité sur cette version ; sinon arrêt et présentation de l'alternative (26.2.0 avec exception documentée).
   Revient sur D-043 point 2 pour gunicorn seulement.
4. **Version de Python dans `versions.json` et `app/analyzer_versions.json`** : elle entre dans l'empreinte `detection_config`
   (l'interpréteur peut changer la détection : base Unicode 15.0 en 3.12, 16.0 en 3.14).
5. **Paramètre unique, option A** : ancre YAML dans `docker-compose.build.yml`, argument de construction `PYTHON_BASE` sans valeur
   par défaut dans les deux Dockerfiles. Autorisation de modifier `.github/workflows/` pour les seules lignes qui passent
   `PYTHON_BASE` ; GitHub Actions reste désactivé (D-042), syntaxe validée par `actionlint`.
6. **Outils** : `ruff target-version = "py314"` et `mypy python_version = "3.14"` ; nouveaux constats signalés, sans reformatage global.
7. **Disque** : suppression des images `obfusk8-local:avant-2bis-*`, des étiquettes locales `:main`, `:latest` et `phase2-*`, et du
   cache de construction (`docker builder prune`). Les images `avant-py314` de l'étape B sont conservées.
8. **Modèles spaCy** : empreinte actuelle acceptée, avec contrôle octet par octet des modèles installés au lot 1. **Limite consignée** :
   GitHub ne publie aucun condensat pour ces fichiers ; l'empreinte garantit « même fichier qu'avant », pas l'authenticité à l'origine.

## D-053 — Mise en œuvre de la phase « Python » — décisions de la session du 2026-10-07 (à valider par l'humain)

1. **`open` (appel système 2) non ajouté au profil seccomp.** Python 3.14 l'appelle une fois par démarrage, par l'allocateur mimalloc
   intégré à CPython (lecture de `/proc/sys/vm/overcommit_memory`, `syscall(SYS_open, …)`). Refusé (`ENOSYS`), mimalloc garde sa valeur
   par défaut, identique à celle de l'hôte (`0`) ; l'interpréteur utilise `pymalloc` pour les objets Python (observé). Alternative
   écartée : l'autoriser, ce qui élargirait la surface sans effet utile. Conséquence : à revoir si l'hôte passe en
   `vm.overcommit_memory=2` ou si `PYTHONMALLOC=mimalloc` est adopté (`seccomp/README.md`).
2. **`pip check` complété par `check_lock.py`** pour les extras : `pip check` ignore les dépendances des extras, il n'aurait donc pas
   vérifié `gunicorn<26.0.0` (D-052 point 3 demandait un contrôle strict). La construction vérifie maintenant les exigences de
   `presidio-analyzer[server]` (tests écrits avant). Alternative écartée : installer avec l'extra déclaré, sans effet avec `--no-deps`.
3. **Version de Python déclarée dès le lot 1** (3.12.15, puis 3.14.8 au lot 3) : l'interpréteur changeait déjà (3.12.13 → 3.12.15),
   l'empreinte `detection_config` le reflète à chaque étape.
4. **Bancs de documents** : annulation de chaque document mesuré (EXT-61), condition pour mesurer sous le quota par utilisateur (D-048).
   `collect_stack_info.sh` lit la version de Presidio dans la distribution installée.
5. **Outils de développement** : réinstallés pour 3.14 dans le même répertoire (`~/.cache/obfusk8-devtools`) ; l'ancien est conservé
   sous `~/.cache/obfusk8-devtools.avant-py314` (retour arrière : `OBFUSK8_DEVTOOLS=…`). `app/run-tests.sh` inchangé.
6. **Workflow de publication** : la base Python est lue dans `docker-compose.build.yml` par une étape `sed` qui échoue si elle est vide,
   puis passée en `build-args` (seules lignes ajoutées, D-052 point 5) ; `actionlint` 1.7.12 sans constat.

## D-054 — Phase 3 (prototype de l'extension) : décisions de l'étape A — décision humaine du 2026-10-07

**Décisions du prompt de phase** :
- **Authentification du prototype : option 3 de D-010** (réutilisation du cookie de session d'oauth2-proxy). **Option 2 obligatoire pour la
  production** (D-045 §C point 18, bloquante) : le code de l'extension la prévoit (abstraction d'authentification, stratégie OIDC fermée,
  construction de production qui refuse le mode « session »).
- **Dépôt de l'extension séparé et privé** (`obfusk8-extension`) jusqu'au pentest.
- **Documents** : l'extension n'en traite aucun ; un bouton ouvre l'interface existante (H-3, D-023).
- **Mode guidé uniquement** : ni script injecté, ni blocage, ni suivi des téléchargements (H-4, D-024, phase ultérieure).

**Décisions sur la conception présentée à l'étape A** (prototype jetable de l'option 3 : cookie `_oauth2_proxy` `SameSite=Lax` envoyé
depuis le panneau latéral avec `credentials: "include"` et la permission d'hôte, `Sec-Fetch-Site: none` ; `Origin: chrome-extension://<id>`
sur les POST, absent sur les GET ; observé dans Chromium de Playwright 1.63.0) :

1. **Navigateurs** : Chrome et Edge 116 et plus, Manifest V3, API `sidePanel`. Firefox plus tard, avec l'option 2 : l'origine d'une extension
   Firefox est propre à chaque installation, une liste blanche figée ne peut pas la couvrir.
2. **Certificat du laboratoire** : autorité de certification propre au laboratoire, **restreinte par `nameConstraints` aux noms `.lab.local`**,
   clé privée hors du dépôt ; certificat `obfusk8.lab.local` servi par Traefik (accord donné pour les fichiers Traefik). Le certificat par
   défaut de Traefik, régénéré à chaque démarrage et sans le nom du service, ne pouvait pas recevoir la confiance d'un poste. Documenter
   l'import sur le poste (Chrome/Edge) et le retrait en fin de laboratoire ; vérifier qu'un certificat d'un autre domaine signé par cette
   autorité est refusé par le navigateur.
3. **Pseudonymisation dans l'extension, à partir de `/analyze`** (et non par `/pseudonymize`) : seule façon de ne pas masquer une détection
   décochée sans paramètre client qui affaiblirait la détection, et de garder une numérotation cohérente d'un prompt à l'autre dans une
   conversation. **Test de conformité obligatoire** : sur tout le corpus des bancs, sans détection décochée, le résultat de l'extension est
   identique octet pour octet à celui de `/pseudonymize`. Vérifier si la propagation D-012 est incluse dans la réponse d'`/analyze` ; sinon,
   la reproduire dans l'extension, testée.
4. **Masquage manuel** d'un passage oublié : oui.
5. **Décochage par valeur** (toutes les occurrences d'une même valeur ensemble) : oui.
6. **Règle d'origine sur `/api/v1/`** : liste blanche `EXTENSION_ALLOWED_ORIGINS` (vide par défaut) ; POST : origine autorisée exigée ;
   GET `/api/v1/version` : origine absente acceptée, origine présente non autorisée refusée ; refus en 403. Accord pour `docker-compose.yml`.
   La documentation de l'option 2 précise que cette règle vise l'authentification par cookie et devra être réexaminée pour les jetons.
7. **Catégorie d'audit `origin_refused`** pour ces refus.
8. **Clé de l'extension de laboratoire** : clé publique versionnée (identifiant stable), clé privée détruite. L'identifiant de production
   relèvera de l'option 2.

**Non tranché par la décision** (recommandation de l'étape A appliquée, à confirmer au compte rendu) : durée de vie maximale de la
correspondance 60 min par défaut (égale à `cookie_expire`), copie du texte restauré autorisée avec avertissement ; TypeScript 7.0.2.

## D-055 — Mise en œuvre de la phase 3 côté serveur — décisions de la session du 2026-10-07 (à valider par l'humain)

1. **Règle d'origine** (D-054 point 6) : comparaison exacte de la valeur d'`Origin` (Chrome envoie des minuscules, sans barre finale) ;
   plusieurs en-têtes `Origin` : refus ; contrôle **après** l'identité (D-035), pour que la ligne d'audit porte l'utilisateur, et
   **avant** toute lecture du corps ; format de la liste vérifié au démarrage (`chrome-extension://[a-p]{32}`), entrée invalide =
   échec du démarrage (`TextApiConfigError`), liste vide avec l'API activée = avertissement au démarrage. Écarté : refuser aussi le
   `GET /version` sans origine (Chrome n'en envoie pas, observé : l'extension ne pourrait plus vérifier la version).
2. **Banc de tests modifié** : `_call`/`_app` (`test_text_api.py`) envoient et autorisent l'origine d'une extension fictive ; deux tests
   qui construisaient leurs propres paramètres (`test_chemin_reel_de_detection_de_main`, `test_normalization_integration.py`) reçoivent
   la même origine. Ces tests n'étaient pas faux : ils décrivent une requête légitime, qui porte désormais une origine (même démarche
   que `tests/doc_headers.py` pour D-048).
3. **Bancs** : origine envoyée par requête (`TEXT_API_HEADERS`), la session gardant l'origine de l'application pour les routes de
   documents ; défaut = extension du laboratoire (identifiant stable), réglable par `BENCH_EXTENSION_ORIGIN`.
4. **Certificat du laboratoire** (D-054 point 2) : autorité EC P-256, `pathLen:0`, 730 jours, `nameConstraints` critique
   (`.lab.local` et `lab.local`) ; certificat serveur EC P-256, 397 jours (sous la limite de 398 jours des navigateurs), seul nom
   `APP_DOMAIN` ; servi comme certificat par défaut de Traefik (`traefik/dynamic/lab-tls.yml`, rechargé sans redémarrage). Clé du
   serveur en 644 dans `traefik/certs/` (parent `traefik/` en 700), même convention que `gateway-secret.yml` : Traefik tourne sans
   `CAP_DAC_OVERRIDE`. `traefik/certs/` (créé par Docker, propriété de root) passé à l'utilisateur `debian` (`sudo chown`, une fois).
   Écarté : clé `root:root` en 600 (exigerait `sudo` à chaque renouvellement).
5. **Collecteur de conformité** : un fil par compte de test qui se connecte (le compte n° 4 échoue, EXT-63) ; sortie refusée dans le
   dépôt (elle reprend les textes du corpus) ; tous les thèmes ; jeu indépendant (D-038) inclus s'il est présent (absent de la VM).
6. **Retour arrière** : images d'avant la phase étiquetées `obfusk8-local:avant-phase3-app` et `-presidio-analyzer` (l'analyseur n'est
   pas reconstruit). `.env` du laboratoire : `ENABLE_EXTENSION_API=true`, `EXTENSION_ALLOWED_ORIGINS=chrome-extension://glaimpfdmfkidcgalcblojmkomplcgpa`.


## D-056 — Mode forcé : mode à part entière, configurable par l'établissement — décision humaine du 2026-10-12 (consignée, non implémentée)

- **Décision** : le mode forcé n'est **pas** un mode par défaut mais un **mode à part entière**, choisi par l'établissement :
  - *guidé* (défaut, comportement actuel) ;
  - *averti* : bandeau quand l'agent colle ou dépose directement sur un site d'IA, il peut continuer ;
  - *forcé* : collage et dépôt directs bloqués et redirigés vers le panneau ; fichiers téléchargés depuis obfusk8 acceptés selon H-4 (D-024) ;
  - éventuellement réglables **par site d'IA**.
- **Réglages** : liste des sites concernés, seuil de longueur de collage, types de fichiers contrôlés, journalisation d'audit
  (métadonnées seulement : site, action, décision, jamais le contenu).
- **Sources de configuration** : la **stratégie gérée** de l'extension (`chrome.storage.managed`), qui fixe un niveau minimal non
  modifiable par l'agent ; une **politique centrale** servie par le serveur (`/api/v1/policy`), réglée dans `.env` ou un fichier monté
  (jamais dans le Dockerfile, qui ne sert qu'à construire l'image). **La plus restrictive l'emporte** : la politique serveur peut durcir
  la stratégie gérée, jamais l'assouplir ; l'agent ne peut rien abaisser.
- **Activation** réservée à l'établissement, après le cadre juridique (information des agents, CSE, AIPD).
- **Phase « option 2 »** : aucune route `/api/v1/policy`, aucun script injecté, aucun blocage. La configuration de l'extension est
  seulement préparée pour accueillir ces réglages sans refonte (combinateurs « le plus restrictif », dépôt `obfusk8-extension`, D-013).

## D-057 — Phase « option 2 » : décisions de l'étape A — décision humaine du 2026-10-12

Contexte : conception présentée à l'étape A (jeton OIDC propre à l'extension, option 2 de D-010). **Essai jetable** (réseau Docker
interne, émetteur OIDC minimal, image oauth2-proxy en service v7.15.5) : jeton d'audience `obfusk8-api` → 202 ; autre audience,
`account`, audience absente, expiré, signature fausse ou d'une autre clé, `alg: none`, autre émetteur, `email_verified=false` → 403 ;
sans groupe autorisé → 401. Code source v7.15.5 lu : audiences acceptées = identifiant du client d'oauth2-proxy + audience de chaque
couple `extra_jwt_issuers` (+ `oidc_extra_audiences`, à ne jamais renseigner) ; le jeton porteur est lu avant le cookie ; avec
`bearer_token_login_fallback=false`, tout en-tête `Authorization` invalide reçoit 403.

1. **Branches** : l'humain a fusionné `feat/ajustements` dans `main` de l'extension et créé `feat/option2` depuis `main` (vérifié :
   `main` = `origin/main` = `feat/option2` = `43bb864`, avance rapide).
2. **Retrait d'`Authorization`** sur les routeurs web (`app`, `app-upload`, `app-cancel`, `app-preview`), avant `oidc-auth` : accord.
   Un jeton de l'extension n'ouvre pas le flux documents.
3. **Émetteur du laboratoire en HTTP** : accepté **uniquement** par la construction de laboratoire de l'extension et pour les noms
   `.lab.local`, avec test ; production en `https:` seulement. D-045 : émetteur HTTPS obligatoire (point 21).
4. **Échange du code par CORS** (« Web origins » du client chez le fournisseur), sans permission d'hôte sur le fournisseur.
5. **Pas de jeton de rafraîchissement** ; renouvellement silencieux (`prompt=none`) ; repli prévu si le silencieux échoue (étape C).
   **Règle** : après tout effacement (verrouillage, inactivité, « Tout effacer », déconnexion), la connexion suivante est
   **obligatoirement interactive** ; le renouvellement silencieux n'est réautorisé qu'après elle. But : sur un poste partagé, empêcher
   qu'un autre agent obtienne en silence un jeton au nom du précédent grâce à la session du fournisseur. Test dédié.
6. **Déconnexion** : locale avec effacement complet par défaut ; déconnexion auprès du fournisseur comme action explicite séparée
   (« Se déconnecter partout »), avec avertissement qu'elle ferme aussi la session web.
7. **Inactivité** : 10 min par défaut, de 1 à 60 min, une stratégie ne pouvant que raccourcir (défaut porté à 60 min par D-058).
8. **`EXTENSION_REQUIRE_BEARER`** : désactivé par défaut (laboratoire), activé en production.
9. **Identité unifiée sur le `sub`**, dans les deux modes (cookie et jeton) et dans tous les flux (API texte et documents) : le `sub`
   (`X-Auth-Request-User`) sert d'identité pour l'audit, les quotas de documents en attente, la propriété des documents (annulation,
   aperçu, finalisation) et la limitation de débit. Le courriel n'est plus exigé ni utilisé comme identité. Identité vide refusée
   (D-035, EXT-47). Tests de non-régression des quotas, de l'annulation et de la limitation de débit. Documentation pour la DPO :
   audit pseudonymisé et procédure de ré-identification.
10. **Diff du `CLAUDE.md`** du compte rendu de la phase 3 (§9) : appliqué.
11. **Risque accepté** (EXT-66) : un jeton dont l'audience est l'identifiant du client d'oauth2-proxy est accepté (vérificateur
    principal) ; seul oauth2-proxy, détenteur du secret de ce client, peut obtenir un tel jeton.

**Constat de mise en œuvre (observé le 2026-10-12)** : oauth2-proxy v7.15.5 renseigne **déjà** `X-Auth-Request-User` avec le `sub`
pour le parcours par cookie (`ProviderData.UserClaim` vaut `sub` par défaut et aucune option ne le change ; `user_id_claim`, obsolète,
ne modifie que la réclamation du courriel) ; vérifié sur la pile du laboratoire avec le compte de test n° 1 (valeur de forme UUID,
différente du courriel). Aucun réglage d'oauth2-proxy n'est donc nécessaire pour le point 9 ; la limitation de débit de Traefik
(`sourcecriterion.requestheadername=X-Auth-Request-User`) était déjà fondée sur le `sub`.

## D-058 — Décisions sur le compte rendu de la phase « option 2 » — décision humaine du 2026-10-12

1. **Reconnexion et inactivité** (extension D-015) : `prompt=login` à chaque connexion interactive **validé** ; délai d'inactivité par
   défaut **60 min** (1 à 60, une stratégie ne pouvant que raccourcir), verrouillage toujours immédiat ; l'**échéance du travail** (30 min)
   n'efface **pas** la connexion (vérifié dans le code, tests dédiés) ; seuls le verrouillage, l'inactivité, « Tout effacer » et la
   déconnexion l'effacent. D-045 points 22 et 23.
2. **Identité chez Entra ID** (EXT-68) : cible, une seule inscription d'application pour oauth2-proxy et l'API ; repli, deux pseudonymes.
   D-045 point 24 ; configuration attendue dans `docs/extension-oidc.md` §6. Mise en œuvre liée côté extension : portées supplémentaires
   par configuration (`oidc.scopes`, extension D-015 point 6), sans laquelle Entra ID ne délivre pas de jeton pour l'API.
3. **Journal d'authentification d'oauth2-proxy** (EXT-67) : **conservé, sans courriel ni donnée directement identifiante** (adresse IP,
   résultat, horodatage). La ré-identification passe par l'annuaire ou les journaux du fournisseur, sous le contrôle de la DSI.
   Configuration et test **proposés, non appliqués** (EXT-67). La note `docs/audit-identite.md` est **acceptée en l'état** comme
   proposition à soumettre à la DPO. D-045 point 25.
4. **Laboratoire** : `ENABLE_EXTENSION_OIDC=true` et le client témoin `obfusk8-test-autre-application` gardés (jetables avec la VM, D-049).
5. **Diffs des `CLAUDE.md`** : présentés à l'humain pour relecture, non appliqués.
6. **Risque accepté** : EXT-66 (jeton dont l'audience est le client d'oauth2-proxy, accepté) reste 🟡 ; seul oauth2-proxy, détenteur du
   secret de ce client, peut obtenir un tel jeton. Avec la cible du point 2 (inscription unique chez Entra ID), ce cas devient le cas
   nominal du jeton de l'extension.

## D-059 — Écarts de la note de fin de phase « option 2 » — décision humaine du 2026-10-12

1. **`oidc.scopes` validé** (extension D-016) : `offline_access` refusé ; vérifié que ce réglage ne vient que de la construction ou de la
   stratégie gérée (lecture seule pour l'extension), jamais de l'agent, test à l'appui ; portée Entra ID à renseigner
   `api://<identifiant>/access_as_user` (`docs/extension-oidc.md` §6, exemple `config/production.entra.example.json` de l'extension).
2. **EXT-67** : proposition validée (journal d'authentification et de requêtes sans `Username` ni `Message` : adresse IP, identifiant de
   requête, résultat, horodatage), **préparée pour application sans être appliquée** : correctif `docs/patches/EXT-67-oauth2-proxy-logging.patch`,
   test `benchmarks/e2e/check_no_identifier_in_logs.py` (référence d'avant observée). **Limite du journal standard** (réclamations d'un jeton
   refusé) : **risque accepté (🟡, EXT-70)** ; journaux d'oauth2-proxy à accès restreint et conservation courte (D-045 point 25).
3. **Diffs des deux `CLAUDE.md` validés et appliqués.**
4. Suite annoncée par l'humain : test manuel (§7 du compte rendu serveur), puis fusions des deux dépôts.

## D-060 — Retours du test manuel de la phase « option 2 » — décision humaine du 2026-10-13

Détail, mesures et options : extension D-017 et compte rendu complémentaire de l'extension (`docs/phase-option2-report.md`).

1. **Renouvellement silencieux du jeton de l'extension : ne fonctionne pas au test manuel.** Diagnostic sans correction (extension
   EXT-E-15) : l'hypothèse « cookies de session de Keycloak marqués `Secure` et perdus en HTTP » est **infirmée** (Keycloak : « Non-secure
   context detected; cookies are not secured » ; session Keycloak bien renvoyée par le navigateur, page de ré-authentification servie) ;
   **aucune requête `prompt=none`** n'a été émise par le poste. Cause reproduite sur la pile du laboratoire : l'extension ne tente le
   renouvellement silencieux qu'à la requête suivante vers l'API, et sa barre de connexion propose entre-temps « Se connecter »
   (connexion interactive, `prompt=login`). Le renouvellement silencieux fonctionne en HTTP au laboratoire quand il est déclenché
   (`prompt=none` 302, jeton 200). Options (Keycloak en HTTPS, jeton de renouvellement, correction de l'interface) présentées ;
   **décision de l'humain attendue**. D-045 point 26 ajouté.
2. **Verrouillage non signalé sous Linux** : hypothèse confirmée ; construction de laboratoire à 1 min d'inactivité pour vérifier le
   repli (extension D-017, défaut inchangé à 60 min). D-045 point 27 ajouté.
3. **Identité visuelle de l'extension** (nom agrandi, logo de `app/branding.py`, icônes) : extension D-017 ; aucun changement côté serveur.

## D-061 — Feuille de route révisée : « Documents dans l'extension » — décision humaine du 2026-10-13 (consignée, non implémentée)

Consignée aussi dans l'extension (D-018). Aucune implémentation dans la phase en cours.

1. **Phase en cours** : terminer l'option 1 (interface du renouvellement silencieux, extension EXT-E-15, D-060 point 1), puis Keycloak
   en HTTPS derrière Traefik (**lot séparé**), puis fusion des deux dépôts.
2. **Phase suivante : « Documents dans l'extension »**. Le **traitement reste sur le serveur** ; l'interface de révision des documents
   passe dans un onglet de l'extension, authentifié par jeton, sur le modèle de l'espace de travail (extension D-010). Lots prévus :
   - (a) **flux documents exposé dans `/api/v1/`** avec le jeton : dépôt, aperçus, détections, finalisation, annulation,
     téléchargement ; **mêmes quotas, limites, audit et identité `sub`** que le flux web (D-057 point 9) ;
   - (b) **onglet « Documents » de l'extension** : révision, coche/décoche, ajout d'un terme à masquer, finalisation, téléchargement ;
     fichiers et aperçus **en mémoire uniquement**, mêmes règles d'effacement que le texte (verrouillage, inactivité, « Tout effacer »,
     déconnexion, D-058 point 1) ;
   - (c) ajout manuel de **zones dessinées** sur l'aperçu.
   L'**interface web documents est conservée** comme accès de secours (postes sans extension, Firefox, usage hors IA).
3. **Ensuite : mode forcé configurable** (D-056), qui s'appuiera sur les **fichiers produits par l'extension** (empreinte connue) en plus
   du suivi des téléchargements (H-4, D-024).
4. **Après le pilote** : décider du retrait éventuel de l'interface web selon l'usage réel.

**Lien avec H-3 (D-023)** : la présente décision **remplace en partie** D-023. Reste valable : l'interface web existante, sa révision
humaine éprouvée et le bouton du panneau qui l'ouvre (accès de secours). Remplacé : « l'extension ne traite aucun document » ; à partir
de la phase « Documents dans l'extension », l'extension porte une interface de révision, mais pas de traitement (le serveur détecte,
caviarde et produit le fichier). Le risque de double maintenance cité par D-023 est accepté, limité par le partage du traitement
serveur ; il sera réévalué au point 4.

**Lien avec H-4 (D-024)** : un fichier finalisé reçu par l'onglet de l'extension a une empreinte calculable sans lire de fichier
déposé a posteriori ; elle complète le suivi des téléchargements pour le mode forcé (point 3), sans le remplacer (interface web de
secours).

**Points relevés dans l'existant (rien à corriger dans la phase en cours, à traiter au lot (a))** :
- D-001 prévoyait qu'un seul routeur `PathPrefix(/api/v1/)` couvre toutes les routes futures. Ce routeur (`app-text`) porte les limites
  du **texte** (`text-bodylimit` 244 096 octets, `text-ratelimit` 60/min) : un dépôt de document y serait refusé. Le lot (a) demandera
  des routeurs dédiés de priorité supérieure sous `/api/v1/` (par exemple `/api/v1/documents/`), reprenant les limites des routeurs web
  (`upload-bodylimit`, 5 dépôts/min, `cancel-bodylimit`, `preview-ratelimit`), sans `oauth2-errors` (réponse 401 en JSON comme
  `app-text`). La conséquence de D-001 devient : un préfixe commun, plusieurs routeurs selon les limites.
- Les routeurs web des documents retirent `Authorization` (D-057 point 2) : à conserver. Le jeton n'ouvrira que les routes
  `/api/v1/` ; l'interface web de secours reste sur le cookie.
- Ne rien ajouter dans la phase en cours qui lie le flux documents au courriel ou au cookie : l'identité est le `sub` (D-057 point 9),
  ce qui permet de reprendre tels quels quotas, propriété et audit au lot (a).

## D-062 — Décisions sur le test manuel du 2026-10-13 et reprise après cinq semaines — décision humaine du 2026-11-29

Consignée aussi dans l'extension (D-019). Branches de la phase : `feat/option2-serveur` et `feat/option2` (extension), rien n'est poussé.

0. **Reprise** : état vérifié le 2026-11-29 (branches, arbres propres, `app/run-tests.sh` 635 réussis, extension `check` 139/139 et
   `browser` 55/55, pile démarrée, ports sur `BIND_ADDRESS` seulement). La veille des dépendances depuis le 2026-10-13 a relevé des
   vulnérabilités HIGH et CRITICAL corrigeables sur des composants en service : **arrêt**, puis **lot de sécurité des dépendances
   validé** par l'humain, avant le point 1 et dans cet ordre :
   - (a) **Pillow 13.0.0** (`app` : 5 CRITICAL et 24 HIGH sur 12.3.0, aucun correctif en 12.x) et **certifi** (`app` et analyseur :
     GHSA-6q48-6c7w-9gw2, CRITICAL) ; reconstruction des images, trace seccomp complète, suite et bancs ;
   - (b) **Traefik 3.7.20** (HIGH, dont GHSA-cp28-5662-543f et GHSA-fh26-gfpp-7xxx) ;
   - (c) **oauth2-proxy 7.15.6**, après lecture de ses changements incompatibles.
   Accord donné pour modifier `docker-compose.yml` pour (b) et (c). Keycloak 26.8.2 est traité avec le point 2 ; image Python 3.14.10,
   filelock, setuptools, docker-socket-proxy et la maintenance ordinaire suivent la cadence habituelle (D-044).
1. **Renouvellement du jeton de l'extension : option 1 validée** (extension EXT-E-15, D-019 point 1). Aucun changement serveur prévu.
2. **Keycloak en HTTPS derrière Traefik : option 2 validée, lot séparé, après le point 1**, commits distincts. Accord donné pour
   modifier `docker-compose.yml`, la configuration Traefik et `oauth2-proxy.cfg`.
   - Point d'entrée Keycloak en TLS par Traefik, certificat `keycloak.lab.local` émis par l'autorité du laboratoire
     (`traefik/generate-lab-cert.sh`) ; `KC_HOSTNAME` en `https` ; oauth2-proxy : `oidc_issuer_url` en `https`, confiance dans
     l'autorité du laboratoire par montage du certificat. **Interdit partout** : `ssl_insecure_skip_verify` ou toute désactivation de la
     vérification TLS.
   - Publication directe du port 8080 supprimée si plus rien n'en dépend (ferme EXT-54) ; sinon, explication et arrêt.
   - Console d'administration (`/admin`) : restriction proposée, justifiée, appliquée et testée (refus hors de la liste).
   - `EXTENSION_OIDC_ISSUER` en `https` ; extension : émetteur `https`, CSP, retrait de l'exception `http:` (D-019 point 2).
   - Bancs et documentation FR/EN à jour ; retour arrière `docker-compose.rollback-keycloak-https.yml`, testé dans les deux sens avant
     d'appliquer.
   - Vérifications : référence d'audience du banc rejouée (mode `tokens` de `benchmarks/e2e/e2e_extension_oidc.py`, D-076 ;
     remplace la mention des « 19 cas », jamais définis), `e2e-lab` complet, plus d'avertissement « Non-secure context », `ss -tlnp`, aucun
     courriel ni contenu utilisateur dans les journaux. Sessions et jetons en cours invalidés (émetteur changé) : prévu dans la
     procédure de test manuel.
3. **Tests faits par l'humain** (rien à coder) : repli sur l'inactivité sous Linux (`oidc-idle1`) et test témoin de détection.
4. **Pour la suite (ne pas commencer)** : après la clôture de l'option 2, EXT-46 (noms en minuscules), puis « Documents dans
   l'extension » (D-061).

Ensuite : compte rendu complémentaire, diff proposé des deux `CLAUDE.md` si nécessaire (relu par l'humain avant application),
procédure de test manuel (§7 du compte rendu serveur) mise à jour.

## D-063 — Mise en œuvre du point 2 de D-062 (Keycloak en HTTPS) — décisions de la session du 2026-11-29 (à valider par l'humain)

1. **Port 443 plutôt que 8080 en TLS.** Keycloak est servi par le point d'entrée `websecure` (443), sur le nom `keycloak.lab.local`, avec
   son propre certificat choisi par SNI (`traefik/dynamic/lab-tls.yml`). Le point d'entrée `keycloak` (8080) et sa publication sont
   retirés : plus rien n'en dépendait (oauth2-proxy passe par Traefik, `keycloak/lab/apply-clients.sh` joint Keycloak dans son conteneur).
   Émetteur : `https://keycloak.lab.local/realms/lab`. Écarté : TLS sur 8080 (un port de plus pour le même service, EXT-54 non fermé).
2. **oauth2-proxy joint Keycloak par Traefik.** L'alias réseau `keycloak.lab.local` passe du conteneur Keycloak à Traefik sur
   `app-internal` ; oauth2-proxy vérifie le certificat avec la seule autorité du laboratoire (`provider_ca_files`,
   `traefik/certs/lab-ca.pem`, copie publique écrite par `generate-lab-cert.sh`) ; aucune option de désactivation de TLS. Écarté : monter
   l'autorité dans le magasin système de l'image (image tierce non modifiée) ; HTTP direct vers le conteneur (l'émetteur doit être le même
   que celui des navigateurs, réclamation `iss`).
3. **Console d'administration** : routeur `keycloak-admin` (priorité 100) sur `/admin` et `/realms/master`, middleware `ipAllowList`
   `KEYCLOAK_ADMIN_ALLOWED_IPS`, **fermé par défaut** (`127.0.0.1/32` : personne à travers Traefik) ; laboratoire : `192.168.1.0/24`
   (réseau local, suggestion de l'humain). Justification : recommandation de keycloak.org (*reverse proxy, exposed paths*) ; les agents
   n'utilisent que `/realms/lab/`. Traefik voit l'adresse réelle du client (observé : `192.168.1.35` pour la VM, `192.168.1.12` pour le poste
   de l'humain le 2026-10-13). Le royaume `master` est inclus car c'est là que l'administrateur se connecte.
4. **Keycloak 26.8.2** (prévu avec ce point, D-062 point 0) sur le même volume (versions correctives), après sauvegarde ; migration
   automatique observée sans erreur.
5. **Retour arrière** : `docker-compose.rollback-keycloak-https.yml` (HTTP sur 8080, alias rendu au conteneur, émetteur HTTP par variables
   d'oauth2-proxy) ; garde la restriction de la console (plus stricte qu'avant). L'extension doit alors être reconstruite avec l'émetteur
   HTTP (`git revert` du commit de l'extension).

## D-064 — EXT-46 (noms tapés en minuscules) et effacements de l'extension — décisions humaines du 2026-12-18

Consignée aussi dans l'extension (D-020). Branches de la phase : `feat/ext46` (serveur) et `feat/nouveau-travail` (extension), rien n'est
poussé.

0. **Reprise** (étape 0, 2026-12-18) : branches à jour avec `origin`, arbres propres, `app/run-tests.sh` 635 réussis, extension `check`
   145/145 et `browser` 56/56, ports sur `BIND_ADDRESS` seulement. La veille des dépendances depuis le 2026-11-29 a relevé des HIGH
   corrigeables sur des composants en service (analyseur : `filelock` 4.0.12, GHSA-v4x8-3wr5-3wq8, `ReadWriteLock` non utilisé ; bases
   Debian de `app` et de l'analyseur : glibc, OpenSSL, shadow ; Traefik 3.7.20 → 3.7.23 ; oauth2-proxy 7.15.6 sans version corrigée en
   amont ; Keycloak 26.8.2 → 26.8.3 ; docker-socket-proxy 0.5.0 → 0.6.0). **Arrêt, puis décision humaine : mises à jour de sécurité
   reportées** à plus tard dans le projet ; on avance sur EXT-46. Rien n'a été appliqué.
1. **Test manuel du 2026-12-18** : option 2 validée par l'humain dans Chromium (Keycloak en HTTPS sans avertissement, renouvellement
   silencieux sans saisie, effacements avec reconnexion interactive) ; EXT-E-15 de l'extension confirmé ✅.
2. **EXT-46 : piste B+C+E retenue**, API texte seulement (étude de l'étape A, `benchmarks/quality/ext46_bench.py`, corpus dédié
   `build_ext46_corpus.py`). Pour la copie analysée seulement, longueur conservée :
   - **B** : un mot en minuscules qui est un prénom de la liste INSEE, et ses voisins en minuscules qui ne sont pas des mots outils,
     sont mis en capitale ;
   - **C** : les deux mots qui suivent un indice (« je suis », « m'appelle », civilités, titres, « dis à », « merci », « avec »,
     signature, élément de liste…) sont mis en capitale ;
   - **E** : un prénom de la liste juste après un indice est une entité PERSON par lui-même, étendue à son nom (avant ou après,
     particules comprises), sauf si le thème exclut PERSON ou autorise cette valeur.
   Écartées : **A** (seconde analyse sur une copie entièrement mise en capitale : +65 faux positifs sur le corpus principal, latence
   doublée, +13 noms seulement au-delà de B+C+E) ; le **début de ligne comme indice** (+11 noms, +8 pièges).
   Objectif validé pour passer EXT-46 à ✅ : au moins 90 % des noms du corpus dédié, au moins 80 % des tournures libres (écrites sans
   la liste des indices), aucune perte sur le corpus principal ni sur les secrets.
3. **Liste de prénoms** : fichier des prénoms de l'INSEE (paru le 16/07/2026, naissances 1900-2025), Licence Ouverte 2.0, archive
   épinglée par son empreinte, prénoms d'**au moins 500 naissances** (5 287), dérivés par `tools/firstnames/build_firstnames.py`
   (`DEPENDENCIES.md`). Seuil sans effet mesurable sur le corpus (100 à 10 000) : choisi pour écarter les prénoms très rares.
4. **Périmètre** : API texte seulement (`_analyze_normalized(..., name_hints_on=True)` par `_text_api_deps`). Le flux documents est
   inchangé : son entrée de l'analyseur est identique octet pour octet (test). L'étendre aux documents demanderait leurs bancs.
5. **Extension** : « Nouveau prompt » fusionne « Nouveau prompt » et « Nouveau travail » (efface travail et correspondance, garde la
   connexion) ; « Tout effacer et se déconnecter » remplace « Tout effacer » et « Se déconnecter » ; « se déconnecter partout » gardé et
   renommé ; voir l'extension D-020.

**Conséquences** : `DETECTION_PIPELINE_VERSION` 2 et `name_hints.VERSION` (règles et empreinte de la liste) dans `detection_config`
(D-030) : l'empreinte change, l'extension le voit ; nouveau module `app/name_hints.py` et sa donnée copiés par le Dockerfile ; 37
tests (`test_name_hints.py`) ; un premier jet quadratique sur les longs textes (341 ms à 20 000 caractères) corrigé avant commit, test
de non-régression sur le rapport des temps. **Régression trouvée par le banc de la pile, puis corrigée** : sous le thème `medical`
(qui exclut ORGANIZATION), la piste C mettait en capitale le mot qui suit « à » (« à L'Agence de Rennes »), lu comme une organisation
englobant la ville : 10 lieux détectés avant EXT-46 étaient exposés (masquage 0,979 sous `medical` contre 0,989 sans thème). Correctif :
un mot élidé n'est jamais mis en capitale ; le banc dédié mesure désormais le corpus principal **sous chaque thème** avec la liste des
valeurs exposées, et vérifie qu'aucune ne l'est devenue. Après correctif : 0,982 sous tous les thèmes (référence 0,973), aucune valeur
nouvellement exposée. Limites mesurées : voir EXT-46.

## D-065 — Décisions sur le compte rendu de la phase « EXT-46 et nouveau travail » — décision humaine du 2026-12-18

Consignée aussi dans l'extension (D-021). Branches `feat/ext46` et `feat/nouveau-travail`, rien n'est poussé.

1. **Détection : piste B+C+E validée, API texte seulement** (D-064). Résultats acceptés : corpus dédié 55 % → 93 %, corpus principal
   0,973 → 0,982, aucune valeur nouvellement exposée, secrets 21/21, latence inchangée. **Hausse des pièges (4,5 % → 16,2 %) acceptée**
   au titre de la doctrine (`CLAUDE.md` §0.1).
   - **Correction demandée, faite** : les mots de fonction hospitaliers (`name_hints.ROLES` : infirmière, aide-soignante, docteur,
     interne, externe, patient, cadre, sage-femme, kiné, médecin, chirurgien, secrétaire, brancardier, anesthésiste, manip, IDE…, au
     masculin et au féminin, au singulier et au pluriel, avec et sans accents ; 149 formes) ne sont **jamais mis en capitale ni pris pour
     un nom** (ajoutés aux mots outils), et sont des **indices** pour `cue_names` seulement : « l'infirmière claire » détecte toujours
     « claire ». Ils ne déclenchent pas la mise en capitale des mots suivants (piste C), pour ne pas toucher « le médecin traitant » ni
     « kiné deux fois ». Justification de la liste : le personnel soignant, médical, médico-technique et administratif d'un service, tel
     qu'on le tape dans une consigne ou une liste de garde ; aucun de ces mots n'est dans la liste de prénoms (vérifié par test).
     Défauts constatés avant correction : « je suis infirmière aux urgences » et « - infirmière » mis en capitale et lus comme PERSON par
     le NER (piège e46-0545), « merci infirmière claire » donnant la personne « infirmière claire ». Règles des indices en version 2
     (`name_hints.VERSION`, empreinte `detection_config`).
   - **Trouvé sur le vrai analyseur, corrigé** (`name_hints.trim_roles`) : le NER lit lui-même « le kiné Hugo » comme la personne
     « kiné Hugo », sans mise en capitale du mot de fonction. Dans l'API texte, un mot de fonction **tapé en minuscules** est retiré des
     bords d'une PERSON du NER, et une PERSON faite seulement de tels mots est retirée (« infirmière » n'est pas un nom) ; le nom reste
     détecté. Un mot de fonction tapé avec une capitale est gardé : il peut être un nom de famille (« Mme Cadre »). Les autres types ne
     sont pas touchés ; le flux documents non plus (test).
   - Formes restantes (prénom seul, en minuscules ou en majuscules) : `docs/BACKLOG-detection.md` point 9.
   - **Biais du corpus (D-038)** : le jeu indépendant reste à constituer ; l'humain fournira des phrases écrites par lui au test manuel,
     ajoutées ensuite comme jeu indépendant (synthétique, jamais de vraies données ; `BACKLOG-detection.md` point 8).
2. **Licence de la liste de prénoms : validée, à deux conditions, appliquées.** Le fichier **reste sous Licence Ouverte / Open Licence
   version 2.0** (pas de relicence en AGPL) : `NOTICE` (FR/EN), section « Données tierces » / « Third-party data » des deux README,
   `DEPENDENCIES.md` et en-tête du fichier. Mention complète : INSEE, « Fichier des prénoms » (État civil), dernière mise à jour de la
   source 16/07/2026 (page lue le 2026-12-18), URL, transformations (regroupement des prénoms rares retiré, minuscules et NFC, doublons
   fusionnés, seuil de 500 naissances, tri). Fichier régénéré depuis l'archive épinglée : prénoms identiques, seul l'en-tête change.
   **D-045** : relecture par le service juridique de l'établissement (risque faible), avant le pilote.
3. **Flux documents** : extension des indices de noms **oui, dans un lot ultérieur**, après le lot de maintenance, avec les bancs
   documents (8 cas, fichiers finaux) avant et après. Rien dans cette phase (`BACKLOG-detection.md` point 10).
4. **Mises à jour de sécurité : calendrier.**
   - **Lot de maintenance immédiatement après la fusion de cette phase**, avant toute nouvelle fonctionnalité. Ordre : Traefik 3.7.23
     (composant exposé) ; bases Debian de `app` et de l'analyseur (glibc, OpenSSL, shadow) ; `filelock` 4.2.1 ; docker-socket-proxy 0.6.0
     (compatibilité de configuration à vérifier) ; Keycloak 26.8.3. Procédure : `docs/maintenance-dependances.md` (vérification à la
     source au moment du lot, `CLAUDE.md` §6).
   - **oauth2-proxy** : pas de version corrective publiée ; mesurer l'atteignabilité des vulnérabilités Go par
     `govulncheck -mode=binary` sur le binaire de l'image, consigner, surveiller la prochaine version. Fait dans le lot de maintenance
     (`govulncheck` à installer dans un conteneur jetable, `CLAUDE.md` §6).
   - **D-045 complété** : **aucun pilote ni pentest avec une vulnérabilité HIGH ou CRITICAL corrigeable** ; les non corrigeables sont
     listées avec leur justification.
5. **`CLAUDE.md`** : diffs des deux dépôts proposés dans le compte rendu complémentaire, relus par l'humain avant application.

**Alternatives écartées** : retirer les mots de fonction des indices (perdrait « l'infirmière claire ») ; en faire des indices de la piste C
(mettrait en capitale « traitant », « deux »… et créerait de nouveaux faux positifs) ; reléguer la liste de prénoms sous AGPL (contraire à
la Licence Ouverte, qui ne l'exige pas, et à la décision).

**Conséquences** : `detection_config` change (règles 2, empreinte de la liste à cause de l'en-tête) ; l'extension le voit, sans autre
modification (`text_api.pseudonymize` inchangé, aucune conformité à rejouer).

## D-066 — Phase « maintenance de sécurité » (2026-12-18) : choix faits pendant la phase

Prompt de phase validé par l'humain (« je valide tout », plan de l'étape A). Branche `feat/maintenance-2026-12`, depuis `feat/ext46` (la
phase EXT-46 n'était ni fusionnée ni poussée, écart signalé à l'étape A ; option validée). Compte rendu : `docs/phase-maintenance-report.md`.

1. **Python 3.14.8 → 3.14.11** dans les deux images (une seule ancre, `x-python-base`) : le prompt autorise un correctif de sécurité de
   Python lui-même, signalé ; 3.14.9 à 3.14.11 en contiennent (libexpat, `tarfile`, `ssl`, `socket.getaddrinfo`, `http.cookies`, TLS
   d'`asyncio`). Mêmes roues `cp314`, verrous inchangés.
2. **`sysinfo` (99) non ajouté au profil seccomp** : appel nouveau de mimalloc 2.5.2 (CPython 3.14.10), refusé sans effet (valeur par
   défaut, comportement de 3.14.8) ; `seccomp/README.md`.
3. **`filelock` 4.6.2** (et non 4.2.1, écart au prompt : 5 avis plus récents corrigés en 4.3.0) ; `setuptools` 84.2.1 (signalé par
   pip-audit). Aucune montée de Presidio, spaCy ou des modèles.
4. **docker-socket-proxy `3.4` épinglée par condensat** : v0.6.0 n'est publiée sous aucune étiquette de version (étiquettes dépréciées).
   Droits comparés par sonde : aucun droit effectif ajouté ; 6 lectures `/libpod/` passent désormais le filtre et reçoivent 404 du moteur
   Docker (`DEPENDENCIES.md`, lot 4).
5. **Traefik reste en 3.7** (3.7.23) ; 3.8.3 hors périmètre (mineure).
6. **Vulnérabilités « corrigeables » que l'amont seul peut corriger** : EXT-72 (oauth2-proxy, Go) et EXT-73 (busybox de Traefik et
   docker-socket-proxy), ouvertes avec leur condition de levée. Au sens strict de D-065, elles bloquent le pilote : **décision humaine**.
7. **Extension** : image de construction `node` 24.21.0 → 24.24.0 (versions de sécurité) ; image Playwright inchangée.

**Alternatives écartées** : images dérivées locales de Traefik et de docker-socket-proxy (`apk upgrade`) et oauth2-proxy recompilé avec
un Go récent (nouveaux artefacts à maintenir, hors « aucun changement de comportement ») ; filelock 4.2.1 (ne corrige pas tout) ;
`lts` plutôt que `3.4` (changera de branche HAProxy sans prévenir).

**Conséquences** : empreinte `detection_config` changée (`python`), résultats de détection identiques (bancs) ; retour arrière par
`docker-compose.rollback-maint.yml`, Keycloak par restauration de sa sauvegarde.

## D-067 — Décisions sur le compte rendu de la phase « maintenance de sécurité » — décision humaine du 2026-12-18

Consignée aussi dans l'extension (D-022). Compte rendu : `docs/phase-maintenance-report.md` ; choix de la phase : D-066.
Numérotation : la décision humaine nomme « D-066 » la règle de report du point 2 ; D-066 était déjà attribuée aux choix faits pendant
la phase, la règle est donc consignée ici (écart signalé à l'humain).

1. **Les 13 vulnérabilités restantes (EXT-72, EXT-73) sont acceptées en attendant l'amont, sans image dérivée.** **D-065 est précisé** :
   « corrigeable » signifie qu'**une version publiée de l'image amont corrige la faille** ; une faille que trivy dit corrigeable mais
   qu'aucune image amont publiée ne corrige n'est pas corrigeable au sens de D-065. Elles sont **revérifiées lors de la passe finale
   avant le pilote** (conditions de levée dans `FINDINGS.md`).
2. **Cadence de veille validée pour la phase pilote et la production** (`docs/maintenance-dependances.md` §7, FR/EN). **D'ici là**,
   les mises à jour de sécurité et les évolutions de détection sont **reportées à la fin du prototype et traitées en une passe unique**.
3. **Diffs de `CLAUDE.md` validés** (comptes rendus EXT-46 §8.6 et maintenance §8, extension compte rendu §5 et D-021), avec la règle
   du point 2 en plus ; appliqués dans les deux dépôts.
4. **Montée de Playwright de l'extension reportée** (passe de fin de prototype).
5. **Fusions préparées sans pousser** : `feat/maintenance-2026-12` contient `feat/ext46` (vérifié) ; extension :
   `chore/maintenance-2026-12` rebasée sur `feat/nouveau-travail`, `tools/run.sh check` et `browser` rejoués. L'humain fusionne
   (avance rapide seulement) et pousse.

**Alternatives écartées** : images dérivées locales (Traefik et docker-socket-proxy avec `apk upgrade`, oauth2-proxy recompilé) :
nouveaux artefacts à maintenir ; mises à jour au fil de l'eau pendant le prototype : remplacées par une passe unique.

**Conséquences** : la passe de fin de prototype comprend la veille complète (§7), la revérification d'EXT-72 et EXT-73, les évolutions de
détection en attente (`BACKLOG-detection.md`, dont le flux documents, D-065 point 3) et Playwright. Le lot de maintenance « avant
toute nouvelle fonctionnalité » (D-065 point 4) est fait (D-066).

## D-068 — Phase « Documents dans l'extension » — décisions humaines du 2026-12-18

Consignée aussi dans l'extension (D-023). Branches `feat/documents-api` (serveur) et `feat/documents` (extension) ; rien n'est poussé.
Feuille de route : D-061 (extension D-018). Priorités : D-067 (mises à jour de sécurité et évolutions de détection reportées ;
garde-fous seulement).

1. **Le caviardage de documents s'intègre à l'extension**, dans un **onglet « Documents »** (page de l'extension, comme l'espace de
   travail), authentifié par le **jeton de l'extension**. L'interface web reste disponible **en secours** ; son retrait sera décidé
   après le pilote. **Même moteur, mêmes règles** : aucune différence de détection entre les deux accès (le flux documents n'a pas les
   indices de noms, D-064). Trois lots : a, API documents sous `/api/v1/` ; b, onglet Documents ; c, zones manuelles.
2. **Jeton obligatoire sur `/api/v1/documents`, partout, laboratoire compris** : une requête authentifiée par le cookie de session est
   refusée (401 `bearer_required`), quelle que soit la valeur d'`EXTENSION_REQUIRE_BEARER`.
3. **Analyse synchrone** (comme l'interface web) pour le prototype. Si un effacement complet (verrouillage, inactivité, « Tout effacer
   et se déconnecter ») survient pendant l'analyse, l'extension, dès qu'elle reçoit la réponse, **supprime immédiatement le travail côté
   serveur** au lieu de l'afficher (test). Si la page a été fermée entre-temps, la durée de conservation du serveur s'applique.
   L'analyse en arrière-plan avec suivi d'état va au backlog. Délais d'attente de Traefik et du `fetch` vérifiés pour un document long
   (OCR compris), valeurs consignées dans le compte rendu.
4. **Résultat effacé au premier téléchargement réussi**, avec un bouton d'effacement disponible à tout moment.
5. **Quota commun** au web et à l'extension pour un même utilisateur (mêmes `MAX_PENDING_JOBS_PER_USER` et `MAX_PENDING_JOBS`).
6. **« Ajout d'un terme à masquer »** (D-061, extension D-018) : hors phase, au backlog.
7. **Accord** pour modifier `docker-compose.yml` (deux routeurs Traefik et le nouveau drapeau) et les deux `env.*.example`
   (`CLAUDE.md` §9).

**Alternatives écartées** : cookie accepté au laboratoire (le jeton est la cible, et il ferme la falsification de requête) ; analyse
asynchrone dès maintenant (plus lourde, au backlog) ; conservation du résultat pendant `FILE_TTL_SECONDS` après téléchargement
(règle du web, plus longue).

## D-069 — Décisions sur le compte rendu de la phase « Documents » — décision humaine du 2026-12-19

Consignée aussi dans l'extension (D-024). Branches `feat/documents-api` (serveur) et `feat/documents` (extension) ; rien n'est poussé.

1. **EXT-74 : pages numérisées traitées comme des images**, dans l'interface web et dans l'extension (même fonction,
   `main._handle_detect_pdf`). Décision **page par page** (`app/pdf_pages.py`) :
   - une page est lue comme une image quand elle n'a **pas de texte exploitable** (moins de 20 lettres ou chiffres extraits :
     `PDF_MIN_TEXT_CHARS`) **ou** quand des images couvrent **50 % ou plus** de sa surface (`PDF_IMAGE_PAGE_COVERAGE`) ;
   - elle est rendue à **300 dpi**, lue par l'**OCR existant** (`_run_ocr`, sans agrandissement), analysée par la même fonction que tout
     texte ; les noms confirmés se propagent aussi vers et depuis ces pages ;
   - à la finalisation, ses zones (détectées gardées et manuelles) sont **gravées dans les pixels** et la page est **reconstruite en une
     seule image JPEG**, sans couche de texte, annotation, champ de formulaire ni lien ; décision prise une fois à la détection et
     rangée dans le travail : aucune page n'est rendue sans son traitement ;
   - **avertissement** à l'agent (FR/EN), page de révision web et onglet Documents : « Document numérisé (pages 2–5) : texte lu par
     reconnaissance optique, moins fiable… » ;
   - **fermeture** : si l'OCR échoue ou expire sur une page, le document est **refusé** avec un message qui nomme la page ;
   - **PDF « avec recherche »** : mesuré, le chemin texte de PyMuPDF noircit bien les pixels sous une zone quand le calque invisible est
     aligné (test) ; mais un calque décalé ou mal reconnu par l'OCR du scanner placerait la zone à côté du nom. Ces pages (image pleine
     page) passent donc **toujours** par le traitement image : écart plus strict que la décision (« si ce n'est pas le cas »), à
     confirmer ;
   - **pages mixtes** (texte et images insérées) : chemin texte, images **signalées** à l'agent (« Images insérées non analysées… ») ;
     leur traitement va au backlog, **bloquant pour le pilote** (D-045 point 28).
   Tests sur le fichier final (texte non extractible, pixels noircis, nom non relu par une OCR du résultat) : PDF numérisé, photo
   enregistrée en PDF, PDF « avec recherche » aligné et décalé, PDF mixte, page où l'OCR échoue ou expire, page tournée.
2. **EXT-75 : refus à l'entrée** des PDF dont le **coût estimé** dépasse `MAX_PDF_ANALYSIS_CHARS` = **45 000** caractères (texte des
   pages texte, plus `PDF_OCR_PAGE_COST_CHARS` = **4 500** par page lue par l'OCR), avant toute analyse, même message dans les deux
   accès ; seuils réglables (`docker-compose.yml`, `env.*.example`). Mesures sur la pile (chaîne complète) : PDF dense 42 660 caractères
   en 50,1 s, 57 015 en 76,7 s ; page numérisée 2,4 s (30 lignes), OCR d'une page dense 5,6 s. **Passe finale** : limite de temps
   réellement appliquée (processus interruptible), **bloquante pour le pilote** (D-045 point 29).
3. **EXT-76 (nouveau constat) : contrôle de propriétaire sur `/api/download`** : propriétaire enregistré à la finalisation web (en
   mémoire, oublié après `FILE_TTL_SECONDS`) ; tout autre appelant reçoit la réponse d'un identifiant inconnu (404) ; test d'isolement
   entre deux utilisateurs. Un redémarrage rend les résultats restants indisponibles (fermeture) jusqu'à leur purge.
4. **`ENABLE_DOCUMENTS_API`** : décision à la préparation du pilote (D-045 point 30) ; `false` par défaut, `true` au laboratoire.
5. **`CLAUDE.md`** : diffs validés, complétés (pages numérisées, seuils, contrôle de propriétaire), appliqués dans les deux dépôts.
6. **Fusions** : commandes `--ff-only` fournies dans le compte rendu, dans l'ordre ; rien n'est exécuté par Claude.

**Alternatives écartées** : avertissement seul, sans OCR (fuite laissée à la vigilance de l'agent) ; OCR de toutes les pages (coût de
plusieurs secondes par page sur des documents texte) ; confiance dans le calque d'un PDF « avec recherche » (non vérifiable) ;
plafond en nombre de pages seul (le coût suit le texte et les pages lues par OCR, pas le nombre de pages) ; propriétaire déduit du nom de fichier (le nom ne
porte pas l'identité, et ne doit pas la porter).


## D-070 — Décisions sur le compte rendu complémentaire D-069 — décision humaine du 2026-12-19

Consignée aussi dans l'extension (D-025). Branches `feat/documents-api` et `feat/documents` ; rien n'est poussé.

1. **PDF « avec recherche »** : toujours traités comme des images (écart de D-069 point 1 validé).
2. **Seuils de 45 000 et 4 500 caractères validés pour le prototype.** Le message de refus propose de découper le document et donne le
   nombre de pages numérisées admises (`MAX_PDF_ANALYSIS_CHARS // PDF_OCR_PAGE_COST_CHARS`, 10) ; l'avertissement des pages numérisées
   précise que **l'écriture manuscrite n'est pas lue** (FR/EN, interface web et onglet Documents ; tests). Le **relèvement des seuils**
   dépend d'EXT-75 (limite de temps réelle, passe finale) et va au backlog.
3. **Lignes de seuils dans `docker-compose.yml`** : validées.
4. **Licence de `main`** (commits faits sur GitHub) : vérifiée par l'humain ; rien à faire ici.
5. **Message du commit f1105be** (« 31 tests » pour 26) : laissé tel quel.

## D-071 — Photos de documents enregistrées en PDF : lecture orientée, redressée, doublée, et refus d'une lecture insuffisante — 2026-12-19

Branche `fix/retours-2026-12-19` (serveur). Origine : test manuel du mode forcé du 2026-12-19 (défaut grave sur EXT-74).

- **Contexte** : une vraie photo de lettre enregistrée en PDF montrait dans l'aperçu des zones minuscules et dispersées, parfois sur
  du vide ; le nom, l'adresse, les dates et le numéro de carte n'étaient pas masqués, et rien n'avertissait l'agent d'un échec.
  **Diagnostic** au laboratoire (outil `benchmarks/e2e/ocr_page_diagnostic.py`, conteneurs jetables, analyseur jetable sur un réseau
  interne dédié, rien dans les journaux de la pile), sur des photos synthétiques d'une lettre inventée (`app/tests/synthetic_photos.py` :
  table colorée et texturée, feuille tournée et vue en perspective, ombre, flou, bruit, JPEG, orientation EXIF) :
  - **pas de défaut de recalage** : les boîtes OCR et les zones (fichier et aperçu) tombent sur les mots, page tournée par `/Rotate`
    comprise (le rendu de la page est la seule géométrie utilisée) ;
  - **défaut de lecture** : une lettre couchée dans la page (pixels stockés de côté par le téléphone, orientation EXIF ignorée par le
    convertisseur) ou à l'envers est lue comme du bruit (227 « mots », confiance moyenne 40, aucune valeur lue, 13 zones sur des débris :
    exactement le symptôme rapporté) ; une feuille tournée de 7° perd l'adresse ; une photo floue ne donne aucun mot, **sans refus** ;
  - **la confiance ne mesure pas ce qui manque** : sous une ombre forte, la lecture laisse de côté la partie sombre de la feuille et
    passe pourtant un seuil de confiance (81,3 et 86 %, numéro de carte perdu).
- **Décision** (`app/page_reading.py`, nouveau module, D-051) :
  1. première lecture en niveaux de gris, comme avant ; **orientation** proposée par la détection d'orientation de Tesseract (OSD,
     `osd.traineddata` déjà dans l'image) **seulement si cette lecture est insuffisante**, et retenue **seulement si elle lit mieux**
     (sur une page floue, l'OSD a proposé 180° et la lecture tournée perdait les six valeurs) ;
  2. **redressement** d'après la pente des lignes de mots lues (à partir de 1,5°, au plus 20°), retenu s'il lit mieux ;
  3. **seconde lecture indépendante**, toujours, de la même géométrie après un **seuillage adaptatif** (Pillow) : les mots des deux
     lectures sont analysés (union des zones) ;
  4. **refus** de la page si la meilleure des deux lectures a une confiance moyenne sous **80** ou moins de **80 %** de mots à 60 ou
     plus, sauf page blanche (aucun mot, rendu uniforme : écart-type des gris sous 8) : « Lecture insuffisante de la page N : reprenez
     la photo bien à plat, nette et éclairée, ou utilisez un scanner. » (FR/EN, 400, interface web et API documents, document entier
     refusé, aucun travail conservé ; journal : chiffres et étapes, jamais de texte) ;
  5. chaque boîte est ramenée dans les pixels du rendu d'origine, arrondie vers l'extérieur (une boîte d'un mot penché grandit un peu,
     jamais ne rétrécit) : zones, aperçu et gravure inchangés.
- **Mesures** (25 cas synthétiques, deux tirages de bruit, puis tests) : 6 valeurs sur 6 lues et masquées dans le fichier final pour
  toutes les photos lisibles, couchée, à l'envers, tournée de 7 et 12°, perspective, fond coloré, ombre et ombre forte (6 tirages) ;
  photo illisible refusée ; page blanche acceptée ; scan propre et droit : aucune orientation demandée, aucun redressement, deux lectures.
  Sans la seconde lecture, 5 des 7 cas d'ombre forte échouent.
- **Alternatives écartées (mesurées)** : seuillage adaptatif appliqué seul à toutes les pages (perd des valeurs sur le flou et le bruit :
  flou 4, nom et carte perdus) ; seuillage Sauvola interne de Tesseract (`thresholding_method=2` : 303 « mots » de bruit sur un flou
  modéré) ; correction d'éclairage en gris (division par le fond flouté : moins bonne partout) ; redressement par profil de projection
  (trompé par le grain de la table : 0° trouvé pour 7°) ; OSD appliquée sans comparaison (voir 1) ; filtrage des mots de faible
  confiance avant analyse (retirerait des mots réels : faux négatifs).
- **Conséquences** :
  - coût : une lecture de plus par page lue par OCR, plus l'OSD et une lecture par étape tentée sur une page difficile. Mesuré
    (chaîne complète) : 10 pages numérisées du banc en 46,0 s (24,5 à 25,0 s avant), photo A4 6,2 à 6,8 s ; page dense de 55 lignes
    9,0 à 9,3 s d'OCR (environ 5 s avant) : 10 pages denses atteindraient l'échéance de 90 s (refus sûr). Seuils d'entrée de D-070
    inchangés ; options dans le compte rendu `docs/retours-2026-12-19-report.md` §5, à décider ;
  - seuils en constantes mesurées du module (comme `PDF_MIN_TEXT_CHARS`), pas de variable d'environnement : aucun changement de
    `docker-compose.yml` ; ils se remesurent avec l'outil de diagnostic et les tests si l'OCR change ;
  - **risque résiduel** : une valeur mal lue de la même façon par les deux lectures (un chiffre d'un numéro de carte) passe les seuils ;
    l'avertissement des pages numérisées (D-069, D-070) reste affiché et la révision humaine reste obligatoire. La perspective n'est pas
    corrigée (lue correctement jusqu'à 25 % sur les photos synthétiques). Amélioration poussée de l'OCR : passe finale (backlog) ;
  - le flux image direct (photo déposée en JPEG ou PNG) n'a ni orientation EXIF ni refus d'une lecture insuffisante : hors de ce lot,
    constat EXT-78.

## D-072 — Décisions sur le compte rendu des retours du 2026-12-19 ; images déposées lues comme les pages image (EXT-78) — 2026-12-19

Décision humaine du 2026-12-19 ; mise en œuvre sur la branche `fix/retours-2026-12-19`.

1. **Coût de la double lecture accepté pour le prototype**, seuils d'entrée inchangés (D-070). Un PDF refusé pour dépassement du
   délai affiche désormais un message qui propose de le découper (`pdf_detection_timeout`, FR/EN ; les autres documents gardent
   `detection_timeout`). La suite relève d'EXT-75, à la passe finale.
2. **EXT-78 corrigé** : une image déposée directement (PNG, JPEG : les seuls formats d'image acceptés) passe par `page_reading.py`,
   dans les deux accès (interface web et API documents, même fonction) :
   - **orientation EXIF** appliquée une fois au dépôt (`_upright_image`) : le travail garde l'image droite, réencodée sans aucune
     métadonnée ; aperçu, lecture et gravure sont dans le même repère. Avant, l'aperçu (octets d'origine, tournés par le navigateur)
     et les zones (pixels stockés) étaient dans deux repères différents pour toute photo de téléphone ; une image sans orientation est
     gardée octet pour octet ;
   - puis orientation par l'OSD, redressement, double lecture et refus comme une page image (« Lecture insuffisante de l'image :
     reprenez la photo bien à plat, nette et éclairée, ou utilisez un scanner. »), sauf image blanche ;
   - agrandissement avant OCR réservé aux images de 4 Mpx au plus (`IMAGE_UPSCALE_MAX_PIXELS`) : mesuré, une photo de 12 Mpx
     agrandie lisait 5 valeurs sur 6 en 4,1 s, non agrandie 6 sur 6 en 2,0 s ; une capture d'écran garde son agrandissement ; l'OSD
     lit l'image à l'échelle de l'OCR divisée par deux (une photo de 3 Mpx à mi-résolution n'avait pas de réponse) ;
   - **gravure = zone montrée** (`_shown_zone_rects`, images et pages image des PDF) : le rectangle englobant de chaque groupe de
     détections, que l'agent voit et exclut d'un bloc. Observé : avec deux lectures, un coin de zone montrée gardait le papier.
3. **Ligne de `CLAUDE.md` validée et appliquée** (complétée des images, D-072).
4. **Fusions toujours en `--ff-only`** ; si les branches ont divergé, rebase de la branche de travail sur la cible à jour, suites
   rejouées, puis commandes `--ff-only` et `push` données à l'humain.

- **Conséquence** : une image sans texte qui n'est pas uniforme (photo d'une personne, d'un objet) est refusée comme illisible : la
  lecture ne peut pas distinguer « rien à lire » de « illisible » ; seule une image presque uniforme est acceptée sans mot. Signalé
  dans le compte rendu, à décider.

## D-073 — Image sans texte lisible confirmée par l'agent ; comptage par zone — décision humaine du 2026-12-19

Branche `fix/retours-2026-12-19` (serveur et extension).

1. **Image sans texte lisible** (lecture insuffisante ou aucun mot, image blanche comprise) : plus de refus (D-072 le refusait). Le
   résultat n'est généré qu'après la **confirmation explicite** de l'agent, dans les deux accès : case obligatoire « Aucun texte lisible
   détecté. obfusk8 ne détecte ni les visages ni les éléments visuels. Je confirme avoir vérifié cette image. » (FR/EN), sur la page de
   révision web (champ `image_checked`, attribut `required`, contrôle refait par le serveur) et dans l'onglet Documents de l'extension
   (champ de révision `unreadable_image`, champ de finalisation `image_checked`, bouton bloqué tant que la case n'est pas cochée). Sans
   confirmation : 400 « Aucun texte lisible n'a été détecté dans cette image… », **le travail est conservé** (contrôle avant de le retirer
   de la file). Zones proposées par la lecture et zones manuelles inchangées. Audit : `image_check_confirmed: true` avec l'identité
   (`sub`) du travail, sans contenu. Une page de PDF lue de façon insuffisante reste refusée (D-071).
2. **Comptage par zone**, journal d'audit compris (`entities_found`, `total_redactions`, métriques) : chaque zone montrée non exclue
   compte une fois, sous le type que portent la plupart de ses détections (égalité : ordre alphabétique) ; zones manuelles et images
   DOCX gardent leur compte. Avec deux lectures OCR, un mot comptait deux fois.
3. **Ligne de `CLAUDE.md` sur les images** : validée en ce qu'elle décrit le traitement ; mise à jour pour la confirmation (D-073).
4. **Détection des visages** : backlog, à discuter pour le pilote (D-045 point 31).

- **Correctif annexe** (EXT-79) : D-072 avait écrit une seconde clé `image_unreadable` dans les fichiers de traduction, qui écrasait la
  clé existante (« Image illisible ou corrompue. ») ; clé d'origine rétablie, test refusant toute clé en double.
- **Alternatives écartées** : confirmation côté client seulement (contournable : le serveur la contrôle) ; refus (D-072, remplacé) ;
  retrait du travail à la première tentative sans case (perte du travail pour un oubli).

## D-074 — Phase « Firefox » : origine de l'extension Firefox — décisions humaines du 2026-12-20 (étude validée)

Consignée aussi dans l'extension (D-029). Branches locales `feat/firefox-serveur` (depuis `feat/text-api`) et `feat/firefox`
(extension) ; rien n'est poussé.

- **Contexte** (étude, observé le 2026-12-20 sur Firefox ESR 153.9.0esr et 162.0.1 officiels, code de Firefox lu) : l'origine d'une
  extension Firefox est `moz-extension://<UUID>`, UUID tiré au hasard à l'installation et rangé dans la préférence
  `extensions.webextensions.uuids` ; Firefox réutilise l'UUID déjà présent dans cette préférence, que la stratégie d'entreprise peut
  fixer (préfixe `extensions.` admis par la stratégie `Preferences`). Avec la permission d'hôte : `POST` avec
  `Origin: moz-extension://<UUID fixé>`, `GET` sans `Origin`, comme Chrome.
- **Décision** :
  1. **UUID fixé par la stratégie** (avec `extensions.webextensions.keepUuidOnUninstall`) et **listé exactement** dans
     `EXTENSION_ALLOWED_ORIGINS` (`moz-extension://` suivi de l'UUID en minuscules) ; **jeton toujours exigé** pour une origine
     `moz-extension://` (401 `bearer_required`, quelle que soit la valeur d'`EXTENSION_REQUIRE_BEARER`) ; démarrage refusé si une
     telle origine est listée sans `ENABLE_EXTENSION_OIDC=true`. Règle Chrome inchangée. Échec fermé vérifié sur la pile quand l'UUID
     est modifié (`about:config`) : Keycloak refuse l'échange du code depuis cette origine, et un jeton valide est refusé (403
     `origin_refused`, corps non lu, audit).
  2. Constructions Firefox de l'extension en **OIDC seulement**, laboratoire compris.
  3. Verrouillage non signalé par Firefox : délai d'inactivité de 60 min gardé, avis à l'agent ; D-058 point 1 précisé (effacement
     immédiat au verrouillage là où le navigateur le signale, sinon au délai d'inactivité) ; D-045 point 32.
  4. Identifiant Gecko du laboratoire `obfusk8-lab@obfusk8.lab.local` ; en production, celui de la configuration de l'établissement.
  5. Prototype en Firefox ESR, paquet non signé installé par stratégie ; rien n'est envoyé à Mozilla ; production : D-045 point 33.
  6. Outil de test de l'extension : client WebDriver BiDi sans dépendance.
  7. **Même client Keycloak** `obfusk8-extension` complété (URI de retour `https://<SHA-1 de l'identifiant Gecko>.extensions.allizom.org/`,
     origine web `moz-extension://<UUID fixé>`, retour de déconnexion).
  8. **Accord** pour corriger le commentaire d'`EXTENSION_ALLOWED_ORIGINS` dans `docker-compose.yml` (commentaire seulement).
- **Alternatives écartées** : toute origine `moz-extension://` acceptée avec un jeton (contrôle réduit à la forme, et Keycloak aurait dû
  accepter toutes les origines web) ; permission d'hôte sur le fournisseur pour Firefox (avertissement à l'installation, inutile avec
  l'UUID fixé).
- **Conséquences** : déploiement Firefox par stratégie obligatoire pour que l'extension fonctionne (sans UUID fixé : connexion et
  analyses refusées) ; tests `test_text_api_origin.py`, `test_documents_api.py` ; contrat §4 et §8.1 FR/EN, `extension-oidc.md` §5,
  `env.*.example`.
- **Décisions humaines du 2026-12-20, suite** : **aucun joker dans une URI de redirection** ; l'URI de retour Firefox est l'URI exacte
  `https://<SHA-1 en hexadécimal de l'identifiant Gecko>.extensions.allizom.org/` (laboratoire :
  `https://0ec2d7d6850e20579e27250dc9f70b6655a13b56.extensions.allizom.org/`, vérifiée dans le client en service le 2026-12-20) ; test
  `app/tests/test_keycloak_lab_clients.py` (échoue si une URI de redirection ou de retour de déconnexion des clients de `keycloak/lab/`
  contient `*`) ; calcul de l'URI de production documenté FR/EN (`extension-oidc.md` §5). Les clients intégrés de Keycloak (`account`,
  `account-console`, `security-admin-console`) gardent leurs URI relatives à joker d'origine : non gérés par `apply-clients.sh`, signalés
  à l'humain. Diff de `CLAUDE.md` appliqué (méthode de travail comprise).

## D-075 — Client Keycloak de test de l'extension (laboratoire seulement) — décision humaine du 2026-12-20 (extension D-030)

- **Contexte** : les tests de bout en bout de l'extension attendaient l'expiration réelle d'un jeton de 5 min.
- **Décision** : client `obfusk8-extension-test` dans `keycloak/lab/` (appliqué par `apply-clients.sh`, **laboratoire seulement**,
  jamais chez un fournisseur réel) : copie exacte d'`obfusk8-extension` (URI de retour exactes, origines, audience `obfusk8-api`,
  PKCE S256, aucun jeton de rafraîchissement), jeton d'accès de **120 s** (60 s demandées : l'extension renouvelle quand il reste moins
  de 60 s, un jeton de 60 s naîtrait « renouvelable »). **Aucun changement de la configuration du serveur ni de sa vérification
  d'audience** : oauth2-proxy vérifie `aud` (`obfusk8-api`), pas `azp`.
- **Vérifications** : `app/tests/test_keycloak_lab_clients.py` (non-dérive : seuls l'identifiant, le nom, la description et la durée du
  jeton diffèrent ; aucune URI à joker) ; `tests/e2e/lab-oidc.test.ts` de l'extension (`aud`, `azp`, 120 s, analyses servies) ; mode
  `tokens` de `benchmarks/e2e/e2e_extension_oidc.py` rejoué (refus d'audience, de signature et d'émetteur).
- **Alternative écartée** : régler temporairement `obfusk8-extension` pendant les tests (repli prévu par la décision, inutile).

## D-076 — Référence d'audience versionnée dans le banc ; lot `chore/tests-rapides` validé — décision humaine du 2026-12-20

- **Lot `chore/tests-rapides` validé** (extension D-030, serveur D-075) : jeton de 120 s, client de test dédié, test Chromium ajouté au
  groupe lent, attentes fixes courtes gardées.
- **Référence d'audience** : les cas de l'essai jetable de l'option 2 (jamais versionnés ; « 19 cas » dans D-062) sont désormais dans le
  mode `tokens` de `benchmarks/e2e/e2e_extension_oidc.py`, **référence permanente**, chacun sur GET `version` et POST `analyze`.
  Jetons signés par le Keycloak du laboratoire : un client témoin par cas (`keycloak/lab/test-<cas>-client.json`, laboratoire seulement,
  appliqués par `apply-clients.sh`). Attendus (observés le 2026-12-20) :
  - refusés par oauth2-proxy (403, réponse non JSON) : audience absente, audience `account`, autre client du même émetteur (audience
    `autre-application`), ID token de l'extension (audience `obfusk8-extension`), courriel non vérifié, signature altérée, charge utile
    altérée, autre émetteur (clé de l'imposteur), `alg: none` sans signature, chaîne non JWT, jeton expiré (client de test de 120 s,
    expiration réelle) ;
  - refusé par oauth2-proxy (401) : audience `obfusk8-api` sans groupe autorisé ;
  - refusé par l'application (403 JSON, D-035) : audience `obfusk8-api` sans `sub` ni courriel ;
  - **acceptés** (200), pour qu'un changement se voie : audience du client d'oauth2-proxy (EXT-66, 🟡) ; **audiences multiples
    contenant `obfusk8-api`** (EXT-80, ⏳, constat de ce lot).
- **Compte final** (observé le 2026-12-20) : **15 cas**, chacun sur deux routes, soit **30 vérifications** : 13 refus (11 par
  oauth2-proxy en 403, 1 en 401 sans groupe, 1 par l'application en 403 JSON) et 2 acceptations surveillées (EXT-66, EXT-80), plus le
  témoin du jeton de 120 s avant échéance ; mode `tokens` entier : 60 vérifications, 0 échec (environ 3 min, dont 2 min d'attente de
  l'expiration réelle).
- **Journal des événements de sécurité** : décision de principe, D-045 point 36.

## D-077 — EXT-80 : vérification d'`azp` par l'application — décision humaine du 2026-12-20

- **Décision** : l'application vérifiera le **client émetteur** du jeton contre une **liste fixe** de clients autorisés, variable
  `EXTENSION_ALLOWED_AZP` (laboratoire : `obfusk8-extension`, et `obfusk8-extension-test` pour les tests de bout en bout seulement).
  **Réalisation à la passe finale** ; EXT-80 reste ⏳ d'ici là. Le mode `tokens` du banc passera alors le cas « audiences multiples » de
  l'acceptation au refus (D-076).
- **Entra ID** (vérifié à la source le 2026-12-20, *Access token claims reference* et *Microsoft Graph app manifest*) : le client est
  `azp` dans un jeton v2.0 et `appid` dans un jeton v1.0 (« only present in v1.0 tokens » / « only present in v2.0 tokens » ; `azp` est
  « a replacement for `appid` »). La version est fixée par l'inscription de **l'API** (`api.requestedAccessTokenVersion` : `null` ou `1`
  → v1.0, `2` → v2.0), « independent of the endpoint or client used to request the access token ». L'application lira donc `azp`, ou à
  défaut `appid` (selon `ver`), jamais les deux pour un même jeton. **Compatible avec l'inscription unique** (D-045 point 24) : le client de
  l'extension est alors cette inscription, son identifiant est la seule valeur de la liste ; recommandation pour le pilote :
  `requestedAccessTokenVersion = 2`, pour un seul format de jeton.
- **EXT-66 couvert en partie** : un jeton dont l'audience est celle d'oauth2-proxy mais obtenu par un autre client sera refusé ; un jeton
  obtenu par oauth2-proxy lui-même ne l'est que si son client n'est pas dans la liste (au laboratoire, `anonymiseur-app` n'y est pas ;
  avec l'inscription unique d'Entra ID, oauth2-proxy et l'extension partagent l'identifiant : EXT-66 y reste entier).
- **Lot `chore/tests-rapides`** : validé (D-076).


## D-078 — Passe finale du prototype : plan validé — décision humaine du 2026-12-20

- **Plan de l'étape A validé** : sept lots empilés (`final/1-auth` … `final/7-cloture`), inventaire consolidé (destinations : lot, pilote,
  après le pilote) dans `docs/passe-finale-report.md`.
- **Base du lot 1** : `docs/ext80-azp` (D-077 inclus).
- **Accords donnés d'avance** (`CLAUDE.md` §9) : D1 `oauth2-proxy.cfg` (EXT-67 : aucun courriel ni donnée directement identifiante dans le
  journal d'authentification) ; D2 configuration statique de Traefik (EXT-71) ; D4 variables et étiquettes ajoutées à
  `docker-compose.yml` aux lots 1 à 4. Chaque modification est listée dans le compte rendu du lot ; tout assouplissement d'un contrôle
  reste un arrêt.
- **EXT-42** (secrets dans les documents) : entre au lot 5, mesures à l'appui, garde-fous habituels.
- **Jeu indépendant** : complété par l'humain avant le lot 5 ; convertisseur `tools/holdout/convert.py` et notice
  `tools/holdout/LISEZMOI.md` (rien du contenu affiché ; moins de 30 phrases : mesure non probante, dite comme telle).
- **EXT-64** : reformatage global par `ruff format` en un commit isolé au lot 6, sans changement de logique, toutes suites rejouées.
- **Disque** : suppression autorisée d'une liste nominative d'images locales (`obfusk8-local:avant-*`, `obfusk8-app:ext46*` antérieures au
  2026-12-19, la plus récente image de retour arrière de chaque service gardée) ; jamais `prune -a` ni de volume. Faite le 2026-12-20
  (26 étiquettes, 2 Go libérés : couches partagées avec les images en service).
- **Conservation du journal des événements de sécurité** : 30 jours par défaut, marqués « à fixer par la DPO ».
- **EXT-43** (compte sans courriel → 500) : un défaut, corrigé au lot 1 (refus propre et documenté, aucun 500, test dédié ; aucun autre
  chemin d'authentification ne renvoie 500).
- **EXT-63** : vérifié par l'humain dans la console Keycloak.

## D-079 — Passe finale, lot 2 : documents interruptibles et en arrière-plan — choix proposés (2026-12-20, à valider)

Mise en œuvre de D-045 point 29 et de D-068 point 3 (EXT-75). Choix réversibles, appliqués et **proposés** à l'humain :
1. **Processus fils par document** (`app/document_worker.py`), méthode `forkserver` (serveur de fork préchargé avec l'application, un
   seul fil : sûr pour PyMuPDF, qui déconseille les fils) ; jamais `fork` depuis l'application (fils multiples). Le fils est **tué**
   (SIGKILL) à `MAX_DETECTION_SECONDS` + `DETECTION_KILL_MARGIN_SECONDS` (90 + 10 s, réglables) ou à l'annulation. Les vérifications
   coopératives gardent leur message précis ; la marge leur laisse le temps de jouer.
2. **Un seul fil documents** conservé (D-019) : un document à la fois ; l'attente d'un document est désormais bornée par l'échéance.
   Un second fil (deux fils en parallèle) reste une option du pilote (mémoire : 163 Mio au repos avec le serveur de fork, limite 1 Gio).
3. **Analyse en arrière-plan** : admission immédiate (taille, identité, quota) ; registre `ANALYSES` en mémoire ; l'analyse est confiée
   directement au fil documents (indépendante de la boucle d'événements) ; échec répondu **une fois** puis oublié ; échecs jamais
   demandés purgés après `JOB_REVIEW_TTL_SECONDS`.
4. **Interface web** : `POST /api/detect` répond une page d'attente (202) qui se recharge toutes les 2 s (`<meta http-equiv="refresh">`,
   sans script) sur `GET /api/analysis/{job_id}` ; annulation par le bouton existant (`/api/cancel/{job_id}`, valable pendant
   l'analyse) ; la page de révision peut désormais être rechargée. Routeur Traefik dédié `app-analysis` (120 par minute et par
   utilisateur, rafale 60).
5. **API documents** : `POST` 202 `{"job_id", "state": "analysing"}` ; `GET` donne l'état puis la révision ; `DELETE` annule pendant
   l'analyse. L'extension interroge chaque seconde, garde l'identifiant du travail en `storage.session` pendant l'analyse (un
   effacement depuis n'importe quelle vue le supprime sur le serveur, D-015), propose « Annuler l'analyse », et reprend l'attente après
   un rechargement.
6. **Seccomp** : `sendmsg`, `epoll_wait`, `open`, `sysinfo` ajoutés (`seccomp/README.md`, méthode d'audit ; aucun appel sensible).
7. **Seuils** (D-070 point 2) remesurés à travers la chaîne, analyse en arrière-plan, échéance réelle active (2026-12-20) : PDF texte
   dense 10, 15 et 20 pages (28 305, 42 660, 57 015 caractères) en 22,2, 48,3 et 73,5 s ; PDF numérisé 10 et 15 pages en 45,6 et
   68,1 s. **`MAX_PDF_ANALYSIS_CHARS` relevé de 45 000 à 60 000** (environ 21 pages denses, 13 pages numérisées au plus), pire cas vers
   75 s sous les 90 s ; `PDF_OCR_PAGE_COST_CHARS` inchangé (4 500). Un dépassement imprévu est tué à 100 s au lieu de bloquer la file.
   `CLAUDE.md` du serveur mentionne encore 45 000 : diff au compte rendu (non appliqué).

**Alternatives écartées** : `spawn` (application réimportée à chaque document) ; `fork` depuis l'application (verrous d'autres fils) ;
tâche `asyncio` (liée à la boucle de la requête) ; interrogation par script dans la page web (inutile : rechargement HTML).

## D-080 — Passe finale, lot 3 : images insérées dans les pages texte — choix proposés (2026-12-21, à valider)

Mise en œuvre de D-045 point 28 (backlog de détection, point 11). Choix réversibles, appliqués et **proposés** :
1. **Lecture dans la région affichée** : pour une page texte qui porte des images, la page est rendue à 300 dpi en ne gardant que les
   régions où elle affiche ses images (placement, recadrage et rotation appliqués : ce que le lecteur voit), le reste en blanc ; lecture
   par `page_reading` comme une page numérisée (orientation comprise). Le texte de la page n'est donc pas lu deux fois.
2. **Valeur trouvée** : zone à la révision ; au fichier final, la page est **reconstruite en image** comme une page numérisée (zones
   gravées dans les pixels, `pdf_pages.rasterize_page`). Les pages dont les images ne contiennent aucune valeur gardent leur texte.
3. **Lecture insuffisante avec du texte** (3 mots reconnus ou plus) : refus du document en nommant la page
   (`pdf_inserted_image_unreadable`) ; **sans texte lisible** (moins de 3 mots reconnus : photo, signature, logo, texte flou au point de
   n'être pas lu) : **confirmation de l'agent** (D-073), comme pour une image déposée ; image blanche : rien. Mesures : 0 mot reconnu
   pour une image sans texte et une signature, 10 pour une étiquette floue (σ = 5 px, refusée), 1 pour σ = 7 px (confirmation).
4. **Très petites images** (moins de 20 pt, 7 mm, dans un sens) : non lues, toujours signalées (« Très petites images non analysées »).
5. **Coût d'analyse** (EXT-75) : une page texte compte aussi `PDF_OCR_PAGE_COST_CHARS` multiplié par la part de la page couverte par ses
   images (un logo d'en-tête pèse peu ; une capture d'une demi-page, la moitié d'une page numérisée).

**Limite consignée** : EXT-81 (partie cachée d'une image recadrée).

## D-081 — Passe finale, lot 4 : journal des événements de sécurité de l'extension — choix proposés (2026-12-21, à valider)

**Contexte** : décision de principe du 2026-12-20 (D-045 point 36, extension D-027) ; modalités fixées par la DPO. Prompt de la
passe finale, lot 4.

**Choix réversibles, appliqués et proposés** :
1. **Route** `POST /api/v1/events` (`app/events_api.py`, drapeau `ENABLE_SECURITY_EVENTS`, exige `ENABLE_EXTENSION_OIDC`) : jeton
   **toujours** exigé, client (`azp`/`appid`) vérifié, `Origin` exigée ; corps strict de trois champs, 512 octets au plus. Routeur
   `app-events` (30 par minute et par utilisateur, rafale 20 ; corps 1 Kio).
2. **Événements** (liste fermée) : `warned_bypass`, `host_access_removed`, `host_access_restored`, `policy_invalid` (envoyés par
   l'extension) ; `image_confirmation` (écrit par le serveur à la finalisation, lié à `audit.log` par l'identifiant du travail : le
   champ `image_check_confirmed` de l'audit est gardé). Autres contournements recherchés à l'étape A : aucun autre dans l'extension (le
   mode guidé n'a pas de contrôle à contourner ; « Nouveau prompt » et l'effacement ne désactivent rien).
3. **Retrait d'autorisation** : comparaison avec la dernière liste connue des hôtes non autorisés (`storage.session`, clé
   `access_snapshot`) ; au premier regard d'une session du navigateur, un hôte déjà sans autorisation compte comme retiré (dit une fois
   par session). Retrait de l'autorisation du **serveur** : l'événement attend dans la file, puisque le serveur n'est plus joignable.
4. **Stratégie invalide** : un événement par session du navigateur ; le mode indiqué est celui de la construction.
5. **File** de l'extension : `storage.session` (clé `security_events`), 50 événements, la plus ancienne part en premier ; vidée dans
   l'ordre, un événement à la fois ; 401, 429, 5xx ou serveur injoignable : gardé ; autre refus : abandonné. Effacée par l'effacement
   complet (jamais par « Nouveau prompt » ni par l'échéance du travail). Construction `oidc` seulement.
6. **Conservation** : rotation chaque nuit, `SECURITY_EVENTS_RETENTION_DAYS` fichiers gardés (30 par défaut, **à fixer par la
   DPO**). **Accès** : celui du dossier d'audit (fichier 600, lecture par l'administrateur de l'hôte) ; tout accès plus fin est à
   définir avec la DPO. Note d'information des agents proposée : `docs/note-agents-evenements.md` (FR/EN).

**Écartés** : journaliser dans `audit-extension.log` (mélange avec l'audit, rotation commune) ; envoyer depuis le script de contenu
(il n'a pas le jeton, et ne doit pas l'avoir) ; inclure l'URL de la page (contenu possible dans le chemin).

## D-082 — Contenu caché des fichiers finaux (EXT-81 à EXT-84) — validé par l'humain le 2026-12-21, changements visibles compris

**Contexte** : demande humaine du 2026-12-21 (EXT-81 et audit du contenu caché des fichiers finaux). Mesure : un mot témoin dans chaque
emplacement où un PDF ou un DOCX peut cacher du contenu, cherché dans tous les objets du fichier final. Presque tous y restaient.

**Choix validés** (`app/hidden_content.py`) :
1. **Listes blanches** : du catalogue et des pages d'un PDF, des relations d'un DOCX, on garde ce qu'exige l'affichage ; tout le reste
   part (pièces jointes, scripts, signets, liens, notes, propriétés, données personnalisées, objets et classeurs incorporés, glossaire).
2. **PDF, champs et annotations** fondus dans la page avant le caviardage (EXT-84) : le document final n'est plus un formulaire.
3. **PDF, page qui cache encore quelque chose** (calque masqué, texte invisible, hors page ou recouvert, image recadrée) : reconstruite en
   image. Elle garde son apparence et perd son texte sélectionnable. La reconstruction efface désormais tout le contenu d'origine.
4. **Images** : EXIF, XMP, commentaires retirés sans recompression (JPEG, PNG) ; image recadrée d'un DOCX réduite à sa partie affichée.
5. **DOCX, texte affiché mais jamais analysé** (EXT-82) : ajouté à l'analyse et à la révision, dans les deux accès. C'est une correction
   d'extraction ; les règles de détection ne changent pas (décision du 2026-12-21 sur la détection).
6. **Conséquences visibles** : liens, signets et champs d'un PDF ou d'un DOCX deviennent du texte simple (numéros de page et sommaire
   gardés) ; les contrôles de contenu d'un DOCX aussi.

   **Audit complété le même jour** (un mot témoin par cas) : quatre fuites de plus, corrigées : texte masqué (`w:vanish`, direct ou par un
   style), ligne de tableau supprimée en suivi, polices incorporées. Le texte masqué n'est plus montré à la révision : il est retiré.

## D-083 — Priorités, lot 5 retiré, lot 6 obligatoire — décisions humaines du 2026-12-21

1. **Détection reportée après le pilote** : le lot 5 est retiré ; passe dédiée, guidée par les retours des premiers utilisateurs (prénoms
   seuls, indices de noms des documents, EXT-18, EXT-32, EXT-40, EXT-41, EXT-42, jeu indépendant). Remplace la réponse sur EXT-42 de
   D-078. Ces limites figurent dans le dossier du pilote, la note d'information et la formation (relecture attentive obligatoire).
2. **Lot 6 obligatoire et non négociable** : aucune vulnérabilité HIGH ou CRITICAL corrigeable dans les images livrées ; chacune des
   restantes justifiée (non corrigeable par l'amont, non atteignable, ou laboratoire seulement). Composants livrés et composants de
   laboratoire distingués.
3. **Lot 7** : le dossier du pilote et le guide de déploiement ont une section « Maintien en condition de sécurité » (mise en production,
   cadence et procédure de mise à jour, qui fait quoi, état daté des vulnérabilités).
4. **Navigateurs** : Edge et Chrome d'abord ; test manuel d'Edge obligatoire avant le pilote ; Firefox secondaire, test manuel
   obligatoire avant un pilote qui l'inclurait.

**Jeu indépendant** : cas **reconstitués** uniquement, inventés à partir du type de manque signalé ; jamais un cas réel, même anonymisé (D-084 point 6).

## D-084 — Graphiques et SmartArt des DOCX retirés sauf choix de l'agent (EXT-83) ; jeu indépendant ; lot 6 — décisions humaines du 2026-12-21

1. **Retirés par défaut** ; l'agent décoche un objet pour le conserver, sur le web et dans l'extension (`app/docx_objects.py`). Son texte
   (titres, étiquettes, séries, valeurs en cache, texte du SmartArt) est affiché avec sa page et passé à la détection.
2. **Détection dans un objet** : le conserver exige une confirmation explicite, revérifiée par le serveur avant la génération (400, le
   travail est gardé).
3. **Graphique conservé** : ni classeur incorporé, ni lien externe, ni formule (noms de feuilles), ni série masquée.
4. **Traces** : audit (`objects_removed`, `objects_kept`) et journal des événements de sécurité (`object_kept` : type d'objet, avec ou
   sans détection) ; jamais de contenu. Objets retirés rappelés avec leur page sur l'écran du résultat.
5. **Choix de mise en œuvre, proposés** : tout autre objet graphique que ce moteur ne sait pas lire est traité de même (« objet
   graphique ») ; les images d'un objet s'ajoutent à la liste des images à masquer ; la **page est estimée** (un DOCX ne contient pas
   ses pages, seulement les sauts de son dernier affichage), et le dit ; en-têtes et notes : l'emplacement remplace la page.
6. **Jeu de test indépendant** : cas reconstitués uniquement (inventés à partir du type de manque signalé), jamais de cas réels, même
   anonymisés.
7. **Lot 6** : correctifs de sécurité seulement. Ni montée majeure ni mise à jour sans motif de sécurité (PyMuPDF 2.3, Presidio 2.2.366) :
   backlog d'après le pilote ; si une vulnérabilité l'impose, arrêt. Keycloak 26.8.4 (laboratoire) : oui.

## D-085 — Passe finale, lot 6 : correctifs de sécurité — choix appliqués (2026-12-21, à valider)

**Contexte** : D-083 point 2, D-084 point 7. trivy, l'API de PyPI et OSV n'annonçaient **rien** sur les paquets Python livrés. Les avis
publiés par les projets eux-mêmes, si : des failles HIGH corrigeables dans `starlette`, `urllib3`, `fastapi`, et des correctifs de sécurité
de libxml2 embarqués dans `lxml` 6.2 (EXT-86).

1. **Appliqués** (versions mineures ou correctives, motif de sécurité) : starlette 1.11.2, urllib3 2.8.1, lxml 6.2.1, python-multipart
   0.0.37, PyYAML 6.0.5, pydantic 2.14.4, websockets 17.4 ; docker-socket-proxy `3.4` et base Python 3.14.11 reconstruits par l'amont ;
   Keycloak 26.8.4 (laboratoire) ; certifi et Firefox 162.0.2 (outils de test).
2. **FastAPI non montée** (CVE-2026-155328, HIGH, EXT-87) : le correctif n'existe qu'à partir de 0.163.2, qui impose
   `opentelemetry-api`, nouvelle dépendance de production (accord humain requis, `CLAUDE.md` §6 et §9 ; D-043 prévoyait ce cas). En
   attendant, la seule route exposée (`/api/audit`) ne déclare plus de paramètre d'URL, et un test interdit d'en déclarer un.
3. **PyMuPDF non montée** : deux failles LOW de MuPDF (CVE-2026-92413, CVE-2026-112036), corrigées dans la version majeure 2.x : backlog.
   **Presidio 2.2.366** : ses correctifs portent sur `presidio-image-redactor`, `transformers` et les images de l'amont, que nous
   n'utilisons pas : backlog.
4. **Traefik non ré-épinglé** : l'image `v3.7.23` reconstruite contient toujours busybox 1.38.0-r9 (EXT-73).
5. **EXT-71** (accord D2) : `--global.aliasheadersstrategy=delete`, vérifié avec un serveur témoin.
6. **EXT-64** : reformatage global, sauf `presidio/analyzer-build/` (copies de l'amont vérifiées par empreinte).
7. **Veille** : `tools/dependencies/advisories.py` ajouté à la procédure mensuelle (`docs/maintenance-dependances.md` §2).

## D-086 — Consultation de l'audit réservée aux administrateurs ; FastAPI 0.163.2 ; cible de fusion (décisions humaines du 2026-12-22)

**Contexte** : compte rendu du lot 7. Tout agent connecté lisait les métadonnées d'audit de tous ; FastAPI restait la seule HIGH
corrigeable (EXT-87, D-085 point 2).

1. **`/api/audit`** : réservée aux membres d'un groupe d'administrateurs, `AUDIT_ADMIN_GROUPS`, comparée exactement aux groupes que
   transmet oauth2-proxy (`X-Auth-Request-Groups`) ; **fermée par défaut** (403) si la variable est vide ; un agent ne voit jamais les
   métadonnées d'un autre. Accord donné pour `docker-compose.yml` et les `env.*.example`. Mise en œuvre : `app/audit_access.py` ;
   l'en-tête de groupes est ajouté à `authResponseHeaders` du forwardAuth (Traefik supprime toute copie fournie par le client) ; routeur
   dédié `app-audit` **sans `oauth2-errors`**, sinon le 403 aurait déconnecté l'agent (EXT-57) ; laboratoire : groupe
   `SG-Anonymiseur-Audit` (`keycloak/lab/apply-audit-admin.sh`). Un changement d'appartenance vaut à la connexion suivante (une heure
   au plus, pas de rafraîchissement de session). Écart signalé : `CLAUDE.md` §3 veut une fonction nouvelle désactivée par défaut, avec un
   comportement identique ; ici, la décision humaine ferme une route ouverte. C'est la règle la plus stricte, elle est appliquée.
2. **FastAPI 0.163.2 et `opentelemetry-api`** : accordés, aux conditions suivantes : licence et santé vérifiées à la source ; verrou avec
   empreintes ; ni SDK ni exportateur ; `OTEL_SDK_DISABLED=true` dans l'image ; preuve qu'aucune connexion sortante n'est tentée ; bancs
   identiques ; trivy final sans HIGH ni CRITICAL corrigeable. 0.163.2 est la première version corrigée ; 0.168.4 existe, mais sans motif
   de sécurité (D-084 point 7). En plus des conditions : la télémétrie propre à FastAPI est coupée dans le code (`telemetry=`).
3. **Diffs des `CLAUDE.md`** proposés au lot 7 : validés, appliqués.
4. **Fusion** : côté serveur, `final/7-cloture` vers `feat/text-api` en avance rapide ; **`main` n'est pas touchée avant le pentest**.
   Côté extension, vers `main`.
5. **D-085, classement du §9 du dossier pilote, EXT-85** : relus par l'humain avec les documents du lot 7. **EXT-85 : limites acceptées
   (🟡) le 2026-12-22.** §9 : validé le 2026-12-22 (D-087). D-085 : validation en attente.

## D-087 — Corrections du dossier de préparation du pilote (décision humaine du 2026-12-22)

**Contexte** : relecture humaine du dossier du lot 7 (`docs/preparation-pilote.md`).

1. **Distribution de l'extension** (Edge, Chrome) : **hébergement interne**, paquet signé avec la clé de l'établissement, manifeste de
   mise à jour interne, installation forcée ; plus de boutique. Nouvelle ligne DSI bloquante : garde et sauvegarde de la clé de signature,
   qui fixe l'identifiant listé dans `EXTENSION_ALLOWED_ORIGINS` (et l'URI de redirection d'Entra ID).
2. **Entra ID** : n'émettre que les groupes affectés à l'application (débordement au-delà de 200 groupes) ; horloge synchronisée (NTP).
3. **Journaux d'oauth2-proxy** : §3 (EXT-70) et §4 (EXT-67) rendus cohérents ; ce qui est journalisé pour une connexion réussie, une
   connexion refusée et un jeton refusé, relu sur le journal du laboratoire.
4. **Licence** : AGPL-3.0, décision d'origine. `LICENSE` repris d'`origin/main`, conforme au texte officiel ; EXT-05 proposé en ✅. Le
   juridique ne garde que les conditions d'usage des services d'IA (entraînement sur les données, lieu d'hébergement).
5. **Formation** : marqueurs à laisser intacts ; « Nouveau prompt » et « Tout effacer et se déconnecter » ; photo floue et image sans
   texte. Écart signalé : seule une **page de PDF** floue est refusée (D-071) ; une **image** floue ou sans texte demande une
   confirmation (D-073). Le dossier décrit le comportement réel.
6. **Dates** : dossier daté de sa dernière mise à jour ; dates du dossier, du guide et de `DEPENDENCIES.md` alignées sur le 2026-12-22.
7. **Classement du §9** : validé.
8. Version anglaise du dossier créée (`docs/pilot-preparation.md`) : elle n'existait pas.

## D-088 — Branches, crochets git, licence, journaux, Entra ID sans P1, distribution interne (décisions humaines du 2026-12-22)

**Contexte** : trois commits (`ef3a107`, `91655aa`, `43b71af`) sont arrivés sur `feat/text-api` après la fusion en avance rapide.

1. **Branches** : les trois commits restent sur `feat/text-api`, sans réécriture. `final/*` supprimées (`git branch -d`, toutes
   fusionnées) dans les deux dépôts. Travail suivant : `chore/decisions-2026-12-22` (serveur), `feat/distribution-interne` (extension).
2. **Crochets git** : il n'y en avait **aucun** (`.git/hooks` ne contenait que les exemples, pas de `core.hooksPath`). Ajoutés dans les
   deux dépôts (`tools/git-hooks/`, installés dans `.git/hooks` par `install.sh`) : `pre-commit` et `pre-merge-commit` refusent un
   commit sur une branche protégée (`main` ; `feat/text-api` au serveur) ; `reference-transaction` refuse tout déplacement d'une branche
   protégée vers un commit qu'aucune autre branche ne contient (cherry-pick, revert, rebase, am, `--no-verify`, observés contournant
   `pre-commit`) ; `merge --ff-only` reste permis. `core.hooksPath=tools/git-hooks` écarté : lu dans l'arbre extrait, il laisse sans
   crochet toute branche qui n'a pas ces fichiers.
3. **EXT-05 ✅** ; en-têtes manquants ajoutés (`app/branding.py`, `app/run-tests.sh`, `generate-secrets.sh`,
   `benchmarks/collect_stack_info.sh`, `traefik/generate-lab-cert.sh`) ; « Licence » de `README.md` en français ; icône `7a7908e`
   reprise (image du projet ; son manifeste C2PA ne contient que la provenance, aucune donnée personnelle). Image `app` reconstruite
   avec le cache : seul `branding.py` diffère (empreintes de `/app` comparées).
4. **Courriel non vérifié** : reproduit au laboratoire ; le journal standard d'oauth2-proxy écrit le courriel en clair (§3 du dossier).
5. **Licence P1 d'Entra ID** : condition de la ligne Entra ID ; repli proposé par rôles d'application, sans assouplir le contrôle
   (dossier §2), à valider au laboratoire et sur le tenant.
6. **Extension** : `docs/configuration.md` corrigé (hébergement interne) ; nouveau lot `feat/distribution-interne`, **bloquant pour le
   pilote** : paquet CRX3 signé avec une clé de l'établissement (jamais versionnée), `update.xml`, exemples de stratégies Edge et Chrome,
   identifiant vérifié contre celui attendu par le serveur (décisions de l'extension).

## D-089 — Validations ; repli par rôles vérifié au laboratoire ; périmètre du pentest (décisions humaines du 2026-12-22)

1. **Validés** : crochets git, EXT-05, courriel non vérifié, licence P1, distribution interne (D-088, extension D-033) ; compléments des
   deux `CLAUDE.md`, appliqués.
2. **Repli « rôles d'application »**, vérifié au laboratoire avec Keycloak : client temporaire `obfusk8-essai-roles` (rôles de client
   dans une réclamation `roles`), oauth2-proxy v7.15.6 jetable réglé par options (`oidc_groups_claim = "roles"`,
   `allowed_group = obfusk8-utilisateur`), sans toucher `oauth2-proxy.cfg` ni `anonymiseur-app`, puis tout supprimé. Sans rôle ou avec
   un rôle étranger : refus (retour 403, `/oauth2/auth` 401) ; avec le rôle : accès, `X-Auth-Request-Groups` = les rôles ; `/api/audit`
   ne reconnaît que le rôle d'audit. Reste à vérifier avec la DSI (D-045 point 37) et au test d'Edge (D-045 point 38).
3. **Groupe lent de l'extension** lancé avant la fusion de `feat/distribution-interne`.
4. **Périmètre du pentest** : interface web (XSS, en-têtes, TLS), distribution interne, journal des événements, connexion de
   l'extension, mouvement latéral depuis `app` ; comptes (administrateur d'audit, agent de plus de 200 groupes), locataire Entra ID de
   test avec P1 ; un MEDIUM non corrigé exige l'acceptation écrite du RSSI, HIGH et CRITICAL bloquent ; date et décisions citées
   vérifiées (« D-022 de l'extension » corrigé en D-022 du serveur). Pas de version anglaise (le document n'en a pas).
