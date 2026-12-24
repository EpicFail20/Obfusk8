# Décisions structurantes — registre

Une ligne par décision : ce qui est décidé et son état. Le texte complet des décisions D-001 à D-089 (contexte, alternatives écartées,
conséquences) est dans [`archives/DECISIONS-detail.md`](archives/DECISIONS-detail.md), tel qu'il était le 2026-12-22 ; le numéro de chaque
ligne y renvoie. Les décisions prises depuis ont leur texte complet à la fin de ce fichier.

États : **En vigueur** · **En partie remplacée** ou **Remplacée** (par la décision citée) · **Reportée** · **Exécutée** (décision ponctuelle,
réalisée, gardée pour mémoire) · **À confirmer** (proposée par une session, validation humaine non retrouvée par écrit).

Une décision nouvelle (`CLAUDE.md` §4) : une ligne dans le tableau de son thème, et son texte complet (contexte, décision, alternatives
écartées, conséquences) dans la dernière section. Une décision qui en remplace une autre le dit, et l'état de l'ancienne est mis à jour.

## API texte et contrat de l'extension

Contrat de référence : [`api-extension.md`](api-extension.md).

| # | État | Décision |
|---|---|---|
| [D-001](archives/DECISIONS-detail.md#d-001--préfixe-versionné-apiv1--validée-2026-10-02-validation-humaine-de-létape-b) | En vigueur | Routes versionnées `/api/v1/` ; `api_version` majeure.mineure dans `/version` (mineure : ajout compatible ; majeure : nouveau préfixe). |
| [D-002](archives/DECISIONS-detail.md#d-002--positions-en-points-de-code-et-en-unités-utf-16--validée-2026-10-02-validation-humaine-de-létape-b) | En vigueur | Positions renvoyées en points de code **et** en unités UTF-16, calculées sur la chaîne reçue. |
| [D-003](archives/DECISIONS-detail.md#d-003--pas-de-score-dans-les-réponses--validée-2026-10-02-validation-humaine-de-létape-b) | En vigueur | Aucun score dans les réponses (scores non calibrés, doctrine §0.2). |
| [D-004](archives/DECISIONS-detail.md#d-004--marqueurs-type_n-fusion-des-chevauchements--validée-2026-10-02-format-type_n-retenu) | En vigueur | Marqueurs `⟦TYPE_N⟧` ; même valeur, même marqueur ; chevauchements fusionnés (union). |
| [D-005](archives/DECISIONS-detail.md#d-005--503-et-non-502-quand-presidio-est-indisponible-sur-les-routes-v1--validée-2026-10-02-validation-humaine-de-létape-b) | En vigueur | 503 avec `Retry-After` quand l'analyseur est indisponible, sur les routes v1 (le flux documents garde 502). |
| [D-006](archives/DECISIONS-detail.md#d-006--plafond-de-corps-propre-aux-routes-v1-dérivé-de-max_text_chars--validée-2026-10-02-validation-humaine-de-létape-b) | En vigueur | Plafond de corps des routes v1 dérivé de `MAX_TEXT_CHARS` (12 × + 4 096 octets), contrôlé dans la route et en bordure. |
| [D-007](archives/DECISIONS-detail.md#d-007--journal-daudit-séparé-audit-extensionlog--validée-2026-10-02-réponse-humaine-à-létape-a) | En vigueur | Journal d'audit séparé `audit-extension.log`, rotation indépendante. |
| [D-008](archives/DECISIONS-detail.md#d-008--limitation-de-débit-par-utilisateur-x-auth-request-user--validée-2026-10-02-validation-humaine-de-létape-b) | En vigueur | Limitation de débit par utilisateur (`X-Auth-Request-User`, reposé par le forwardAuth). |
| [D-009](archives/DECISIONS-detail.md#d-009--analyse-du-corps-dans-la-route-sans-le-422-par-défaut-de-fastapi--validée-2026-10-02-validation-humaine-de-létape-b) | En vigueur | Corps analysé dans la route, erreurs génériques traduites ; jamais le 422 de FastAPI qui recopie l'entrée. |
| [D-011](archives/DECISIONS-detail.md#d-011--révision-humaine-déléguée-à-lextension--validée-2026-10-02-réponse-humaine-à-létape-a) | En vigueur | Révision humaine déléguée à l'extension ; l'API renvoie des positions exploitables. |
| [D-012](archives/DECISIONS-detail.md#d-012--propagation-des-valeurs-exactes-à-tous-les-types-routes-texte--validée-2026-10-02-validation-humaine-de-létape-b) | En vigueur | Toute autre occurrence exacte d'une valeur détectée est signalée, quel que soit son type (3 caractères au moins). |
| [D-013](archives/DECISIONS-detail.md#d-013--source-de-presidio_version--validée-2026-10-02-validation-humaine-de-létape-b) | En vigueur | `presidio_version` : empreinte des reconnaisseurs chargés (`detection_config`) plutôt qu'un numéro de version. |
| [D-015](archives/DECISIONS-detail.md#d-015--reconnaisseurs-propres-à-lapi-texte-dans-appthemesextension--validée-2026-10-02-validation-humaine-de-létape-b) | En vigueur | Reconnaisseurs propres à l'API texte dans `app/themes/extension/` (secrets, carte, NIR), envoyés comme reconnaisseurs ponctuels. |
| [D-030](archives/DECISIONS-detail.md#d-030--detection_config-inclut-une-version-de-la-normalisation--décision-humaine-du-2026-10-05-phase-21) | En vigueur | `detection_config` inclut une version de la normalisation. |
| [D-031](archives/DECISIONS-detail.md#d-031--type-retenu-lors-dun-chevauchement--décision-humaine-du-2026-10-05-phase-21) | En vigueur | Chevauchement : type le plus spécifique selon un ordre fixe ; la zone masquée reste l'union. |

## Authentification et identité

Guide : [`extension-oidc.md`](extension-oidc.md) ; note DPO : [`audit-identite.md`](audit-identite.md).

| # | État | Décision |
|---|---|---|
| [D-010](archives/DECISIONS-detail.md#d-010--authentification-de-lextension--options-pour-la-phase-suivante--option-1-retenue-pour-la-phase-2-d-020--options-2-et-3-ouvertes-début-de-phase-3) | Remplacée par D-020, D-054, D-057 | Options d'authentification de l'extension : option 1 (401 brut, D-020), option 3 pour le prototype (D-054), option 2 pour la production (D-057). |
| [D-020](archives/DECISIONS-detail.md#d-020--authentification-de-lextension-en-phase-2--401-en-texte-brut--validée-décision-humaine-du-2026-10-04) | En vigueur | Routes v1 sans `oauth2-errors` : 401 en texte brut, le client se fie au code HTTP seul. |
| [D-035](archives/DECISIONS-detail.md#d-035--comptes-sans-courriel-et-identité-obligatoire-sur-apiv1--décision-humaine-du-2026-10-05) | En vigueur | Comptes sans courriel admis ; 403 sur `/api/v1/` si l'identité est vide. |
| [D-057](archives/DECISIONS-detail.md#d-057--phase--option-2---décisions-de-létape-a--décision-humaine-du-2026-10-12) | En vigueur | Option 2 : jeton OIDC propre à l'extension, audience exacte `EXTENSION_OIDC_AUDIENCE`, identité = `sub` dans tous les flux. |
| [D-058](archives/DECISIONS-detail.md#d-058--décisions-sur-le-compte-rendu-de-la-phase--option-2---décision-humaine-du-2026-10-12) | En vigueur | `prompt=login` à chaque connexion interactive ; inactivité 60 min par défaut ; l'échéance du travail n'efface pas la connexion ; une seule inscription Entra ID (EXT-68). |
| [D-059](archives/DECISIONS-detail.md#d-059--écarts-de-la-note-de-fin-de-phase--option-2---décision-humaine-du-2026-10-12) | En vigueur | `oidc.scopes` (sans `offline_access`) ; journal d'oauth2-proxy sans courriel (EXT-67). |
| [D-060](archives/DECISIONS-detail.md#d-060--retours-du-test-manuel-de-la-phase--option-2---décision-humaine-du-2026-10-13) | En vigueur | Retours du test manuel de l'option 2 : renouvellement silencieux diagnostiqué (extension EXT-E-15), points pilote 26 et 27. |
| [D-077](archives/DECISIONS-detail.md#d-077--ext-80--vérification-dazp-par-lapplication--décision-humaine-du-2026-12-20) | En vigueur | Client émetteur du jeton (`azp`, `appid` chez Entra ID) vérifié contre `EXTENSION_ALLOWED_AZP` (EXT-80, réalisé à la passe finale). |
| [D-086](archives/DECISIONS-detail.md#d-086--consultation-de-laudit-réservée-aux-administrateurs--fastapi-01632--cible-de-fusion-décisions-humaines-du-2026-12-22) | En vigueur | `/api/audit` réservée aux groupes `AUDIT_ADMIN_GROUPS`, fermée par défaut ; FastAPI 0.163.2 sans télémétrie ; cible de fusion. |
| [D-087](archives/DECISIONS-detail.md#d-087--corrections-du-dossier-de-préparation-du-pilote-décision-humaine-du-2026-12-22) | En vigueur | Corrections du dossier du pilote : distribution interne de l'extension, groupes Entra ID affectés à l'application, journaux. |
| [D-089](archives/DECISIONS-detail.md#d-089--validations--repli-par-rôles-vérifié-au-laboratoire--périmètre-du-pentest-décisions-humaines-du-2026-12-22) | En vigueur | Validations du 2026-12-22 ; repli par rôles d'application (sans licence P1) vérifié au laboratoire ; périmètre du pentest. |

## Détection

Pistes ouvertes : [`BACKLOG-detection.md`](BACKLOG-detection.md).

| # | État | Décision |
|---|---|---|
| [D-014](archives/DECISIONS-detail.md#d-014--normalisation-unicode-supplémentaire--validée-2026-10-04-décision-humaine-de-létape-a-de-la-phase-2--mise-en-œuvre-en-phase-2-étape-b) | En vigueur | Normalisation Unicode supplémentaire seulement après mesure, toujours avec table de correspondance des positions. |
| [D-017](archives/DECISIONS-detail.md#d-017--module-regex-de-développement-à-la-version-de-lanalyseur--validée-par-délégation-étape-d-2026-10-02) | En vigueur | Module `regex` de développement à la version de l'analyseur (parité du moteur de motifs). |
| [D-018](archives/DECISIONS-detail.md#d-018--heuristiques-des-affectations-de-secrets--validée-par-délégation-étape-d-2026-10-02) | En vigueur | Secrets en affectation : seule la valeur est marquée ; références et littéraux exclus. |
| [D-027](archives/DECISIONS-detail.md#d-027--filtre-propn-ext-18-conservé-à-titre-provisoire--décision-humaine-du-2026-10-05) | En vigueur | Filtre PROPN (EXT-18) gardé à titre provisoire ; décision définitive reportée après le pilote (D-083). |
| [D-028](archives/DECISIONS-detail.md#d-028--détection-des-secrets-étendue-à-tous-les-flux-ext-42--décision-humaine-du-2026-10-05-phase-21) | Réalisée (D-091, 2026-12-22) | Secrets étendus au flux documents (EXT-42), après mesure des faux positifs. |
| [D-029](archives/DECISIONS-detail.md#d-029--jonction-des-lignes-dun-même-bloc-pdf-pour-lanalyse-ext-41--décision-humaine-du-2026-10-05-phase-21) | Réalisée (D-091, 2026-12-22) | Jonction des lignes d'un même bloc PDF pour l'analyse (EXT-41). |
| [D-032](archives/DECISIONS-detail.md#d-032--motif--titre-ou-fonction--prénom-nom--ext-32--décision-humaine-du-2026-10-05-phase-21) | Reportée (D-039, D-083) | Motif « titre ou fonction + Prénom Nom » (EXT-32). |
| [D-034](archives/DECISIONS-detail.md#d-034--zone--antécédents--disparue--écart-accepté--décision-humaine-du-2026-10-05) | Exécutée | Zone « Antécédents » disparue après la recomposition NFD : écart accepté. |
| [D-038](archives/DECISIONS-detail.md#d-038--jeu-de-test-indépendant-holdout-hors-dépôt--décision-humaine-du-2026-10-05) | En vigueur | Jeu de test indépendant hors dépôt (`~/obfusk8-holdout.jsonl`), chiffres agrégés seulement. |
| [D-039](archives/DECISIONS-detail.md#d-039--priorité-au-prototype-sûr--phase-21-annulée--décision-humaine-du-2026-10-05) | En vigueur | Priorité au prototype sûr ; qualité de détection en amélioration continue ; phase 2.1 annulée. |
| [D-064](archives/DECISIONS-detail.md#d-064--ext-46-noms-tapés-en-minuscules-et-effacements-de-lextension--décisions-humaines-du-2026-12-18) | En vigueur | EXT-46 (noms en minuscules) : indices de noms pour l'API texte ; effacements de l'extension. |
| [D-065](archives/DECISIONS-detail.md#d-065--décisions-sur-le-compte-rendu-de-la-phase--ext-46-et-nouveau-travail---décision-humaine-du-2026-12-18) | En vigueur | Indices de noms validés (API texte seulement) ; mots de fonction hospitaliers ; aucun pilote avec une HIGH ou CRITICAL corrigeable. |
| [D-083](archives/DECISIONS-detail.md#d-083--priorités-lot-5-retiré-lot-6-obligatoire--décisions-humaines-du-2026-12-21) | En vigueur | Détection reportée après le pilote (lot 5 retiré) ; lot 6 de sécurité obligatoire. |

## Documents

Flux décrits dans [`architecture.md`](architecture.md#3-flux).

| # | État | Décision |
|---|---|---|
| [D-019](archives/DECISIONS-detail.md#d-019--un-fil-dexécution-unique-pour-tout-usage-de-pymupdf--validée-décision-humaine-du-2026-10-04) | En vigueur | Un fil d'exécution unique pour tout usage de PyMuPDF. |
| [D-023](archives/DECISIONS-detail.md#d-023--documents--lextension-redirige-vers-linterface-existante--consignée-décision-humaine-du-2026-10-04) | Remplacée par D-061, D-068 | L'extension redirigeait vers l'interface web pour les documents. |
| [D-026](archives/DECISIONS-detail.md#d-026--repli-de-localisation-pdf-par-positions-de-caractères-ext-35-et-correction-dext-37--validée-décision-humaine-du-2026-10-04) | En vigueur | Repli de localisation PDF par positions de caractères (EXT-35) ; correction d'EXT-37. |
| [D-048](archives/DECISIONS-detail.md#d-048--décisions-sur-létape-a-de-la-phase--disponibilité---décision-humaine-du-2026-10-07) | En partie remplacée par D-063 | Phase « disponibilité » : quota par utilisateur, annulation, contrôle d'origine ; relais 8080 de Keycloak remplacé par 443 (D-063). |
| [D-050](archives/DECISIONS-detail.md#d-050--mise-en-œuvre-de-la-phase--disponibilité---décisions-de-la-session-du-2026-10-07-à-valider-par-lhumain) | En vigueur (validée par D-051 point 1) | Mise en œuvre de la disponibilité : ordre des contrôles, `doc-auth-errors` (EXT-57) ; code dans `main.py` (règle remplacée par D-051 point 5). |
| [D-068](archives/DECISIONS-detail.md#d-068--phase--documents-dans-lextension---décisions-humaines-du-2026-12-18) | En vigueur | Documents dans l'extension : onglet authentifié par jeton, traitement sur le serveur, `ENABLE_DOCUMENTS_API`. |
| [D-069](archives/DECISIONS-detail.md#d-069--décisions-sur-le-compte-rendu-de-la-phase--documents---décision-humaine-du-2026-12-19) | En vigueur | Pages numérisées lues par l'OCR (EXT-74) ; coût d'entrée d'un PDF (EXT-75) ; téléchargement réservé au propriétaire (EXT-76). |
| [D-070](archives/DECISIONS-detail.md#d-070--décisions-sur-le-compte-rendu-complémentaire-d-069--décision-humaine-du-2026-12-19) | En partie remplacée par D-079 | PDF « avec recherche » traités comme images ; seuil de 45 000 caractères relevé à 60 000 (D-079). |
| [D-071](archives/DECISIONS-detail.md#d-071--photos-de-documents-enregistrées-en-pdf--lecture-orientée-redressée-doublée-et-refus-dune-lecture-insuffisante--2026-12-19) | En vigueur | Page image : orientation, redressement, double lecture, refus d'une lecture insuffisante. |
| [D-072](archives/DECISIONS-detail.md#d-072--décisions-sur-le-compte-rendu-des-retours-du-2026-12-19--images-déposées-lues-comme-les-pages-image-ext-78--2026-12-19) | En partie remplacée par D-073 | Images déposées lues comme les pages image (EXT-78) ; le refus d'une image sans texte est remplacé par la confirmation (D-073). |
| [D-073](archives/DECISIONS-detail.md#d-073--image-sans-texte-lisible-confirmée-par-lagent--comptage-par-zone--décision-humaine-du-2026-12-19) | En vigueur | Image sans texte lisible générée seulement après la confirmation explicite de l'agent ; comptage par zone. |
| [D-079](archives/DECISIONS-detail.md#d-079--passe-finale-lot-2--documents-interruptibles-et-en-arrière-plan--choix-proposés-2026-12-20-à-valider) | En vigueur (validée le 2026-12-21) | Lot 2 : un processus fils par document, tué à l'échéance ; travail en arrière-plan ; `MAX_PDF_ANALYSIS_CHARS` à 60 000. |
| [D-080](archives/DECISIONS-detail.md#d-080--passe-finale-lot-3--images-insérées-dans-les-pages-texte--choix-proposés-2026-12-21-à-valider) | En vigueur (validée le 2026-12-21) | Lot 3 : images insérées des pages texte lues dans leur région affichée. |
| [D-082](archives/DECISIONS-detail.md#d-082--contenu-caché-des-fichiers-finaux-ext-81-à-ext-84--validé-par-lhumain-le-2026-12-21-changements-visibles-compris) | En vigueur | Contenu caché des fichiers finaux retiré par listes blanches (EXT-81 à EXT-84). |
| [D-084](archives/DECISIONS-detail.md#d-084--graphiques-et-smartart-des-docx-retirés-sauf-choix-de-lagent-ext-83--jeu-indépendant--lot-6--décisions-humaines-du-2026-12-21) | En vigueur | Graphiques et SmartArt des DOCX retirés sauf choix de l'agent (EXT-83) ; jeu indépendant ; lot 6. |
| [D-093](#d-093--documents-longs--plafond-relevé-en-corrigeant-la-cause--décision-humaine-du-2026-12-23-mise-en-œuvre-à-valider) | En vigueur (validée le 2026-12-24) | Documents longs : localisation et regroupement sans travail répété, analyses en file avec progression, plafonds relevés (100 pages denses, 50 numérisées). |
| [D-094](#d-094--compléments-de-perfpdf-longs-avant-fusion--décisions-humaines-du-2026-12-24) | En vigueur (validée le 2026-12-24) | Compléments de perf/pdf-longs : images DOCX (EXT-94), plafond en mégaoctets des documents en attente, équité de la file, ordre de la passe 2 (EXT-92). |
| [D-095](#d-095--répartir-le-traitement-sur-plusieurs-vm--décision-humaine-du-2026-12-24-étude) | Étude (mise en œuvre après mesures et validation) | Plusieurs VM de traitement derrière une entrée, pour 50 agents : aiguillage par identifiant, quotas par VM, TLS mutuel, journaux locaux de référence. |
| [D-096](#d-096--dimensionner-une-vm-pour-50-agents--décisions-humaines-du-2026-12-24) | En vigueur (validée le 2026-12-24) | Une seule VM d'abord, mesurée à 50 agents ; plafonds mémoire par taille du service `app` (4 Go et 8 Go). |
| [D-097](#d-097--quatre-correctifs-de-charge-ext-95-à-ext-98--décisions-humaines-du-2026-12-24) | En vigueur (à valider) | Aperçus dans un processus fils, attente bornée dans la file, limites web par adresse à 50 agents, maintien des connexions. |

## Extension (côté serveur)

Décisions propres à l'extension : registre du dépôt `obfusk8-extension`.

| # | État | Décision |
|---|---|---|
| [D-022](archives/DECISIONS-detail.md#d-022--modèle-de-menace-de-lextension--consignée-décision-humaine-du-2026-10-04) | En vigueur | Modèle de menace de l'extension : erreur humaine et contournement trop aisé, pas l'initié déterminé. |
| [D-024](archives/DECISIONS-detail.md#d-024--mode-forcé--contrôle-des-dépôts-de-fichiers-par-suivi-des-téléchargements--consignée-décision-humaine-du-2026-10-04) | Remplacée par D-056 | Mode forcé par suivi des téléchargements ; remplacé par le mode à part entière (D-056) et la reconnaissance par empreinte (extension D-026). |
| [D-054](archives/DECISIONS-detail.md#d-054--phase-3-prototype-de-lextension--décisions-de-létape-a--décision-humaine-du-2026-10-07) | En vigueur | Phase 3 : prototype authentifié par cookie de session (option 3), dépôt séparé, pseudonymisation dans l'extension à partir de `/analyze`, liste blanche d'origines. |
| [D-055](archives/DECISIONS-detail.md#d-055--mise-en-œuvre-de-la-phase-3-côté-serveur--décisions-de-la-session-du-2026-10-07-à-valider-par-lhumain) | À confirmer | Mise en œuvre de la phase 3 côté serveur (règle d'origine, bancs, certificat du laboratoire). |
| [D-056](archives/DECISIONS-detail.md#d-056--mode-forcé--mode-à-part-entière-configurable-par-létablissement--décision-humaine-du-2026-10-12-consignée-non-implémentée) | En vigueur | Mode forcé : trois modes (guidé, averti, forcé) choisis par l'établissement. |
| [D-061](archives/DECISIONS-detail.md#d-061--feuille-de-route-révisée---documents-dans-lextension---décision-humaine-du-2026-10-13-consignée-non-implémentée) | En vigueur | Feuille de route : documents dans l'extension, traitement sur le serveur. |
| [D-074](archives/DECISIONS-detail.md#d-074--phase--firefox---origine-de-lextension-firefox--décisions-humaines-du-2026-12-20-étude-validée) | En vigueur | Firefox : origine `moz-extension://<UUID fixé par la stratégie>`, listée exactement ; jeton toujours exigé. |
| [D-075](archives/DECISIONS-detail.md#d-075--client-keycloak-de-test-de-lextension-laboratoire-seulement--décision-humaine-du-2026-12-20-extension-d-030) | En vigueur | Client Keycloak de test `obfusk8-extension-test` (jetons de 120 s), laboratoire seulement. |
| [D-076](archives/DECISIONS-detail.md#d-076--référence-daudience-versionnée-dans-le-banc--lot-choretests-rapides-validé--décision-humaine-du-2026-12-20) | En vigueur | Référence d'audience versionnée dans le banc (`e2e_extension_oidc.py tokens`) ; lot `chore/tests-rapides` validé. |
| [D-081](archives/DECISIONS-detail.md#d-081--passe-finale-lot-4--journal-des-événements-de-sécurité-de-lextension--choix-proposés-2026-12-21-à-valider) | En vigueur (validée le 2026-12-21) | Lot 4 : journal des événements de sécurité de l'extension (`POST /api/v1/events`, `ENABLE_SECURITY_EVENTS`). |

## Infrastructure, images et maintenance

Procédures : [`maintenance-dependances.md`](maintenance-dependances.md), [`DEPENDENCIES.md`](DEPENDENCIES.md), [`../seccomp/README.md`](../seccomp/README.md).

| # | État | Décision |
|---|---|---|
| [D-016](archives/DECISIONS-detail.md#d-016--tests-exécutés-dans-un-conteneur-jetable-sous-le-profil-seccomp--validée-2026-10-02-validation-humaine-de-létape-b) | Remplacée par D-016 (mise à jour) | Tests dans un conteneur jetable sous le profil seccomp. |
| [D-016 (mise à jour)](archives/DECISIONS-detail.md#d-016-mise-à-jour--tests-montés-dans-un-conteneur-jetable-de-limage-de-production--phase-2-bis-2026-10-05) | En vigueur | D-016 (mise à jour) : `app/run-tests.sh`, conteneur jetable de l'image de production, tests montés en lecture seule. |
| [D-033](archives/DECISIONS-detail.md#d-033--objectifs-de-latence-en-valeur-absolue--décision-humaine-du-2026-10-05) | En vigueur | Objectifs de latence en valeur absolue : p95 < 100 ms sous 2 000 caractères. |
| [D-036](archives/DECISIONS-detail.md#d-036--latence-à-plusieurs-utilisateurs-acceptée-pour-un-pilote-restreint--décision-humaine-du-2026-10-05) | En vigueur | Latence à plusieurs utilisateurs acceptée pour un pilote restreint ; second worker réévalué avec les métriques du pilote. |
| [D-037](archives/DECISIONS-detail.md#d-037--masquage-de-la-version-doauth2-proxy-ext-44--décision-humaine-du-2026-10-05) | En vigueur | Version d'oauth2-proxy masquée (`footer = "-"`, EXT-44). |
| [D-040](archives/DECISIONS-detail.md#d-040--choix-de-létape-a-de-la-phase-2-bis--décision-humaine-du-2026-10-05) | En partie remplacée par D-052 | Phase 2 bis : `presidio-anonymizer` retiré, images épinglées par condensat ; Python 3.12 remplacé par 3.14 (D-052). |
| [D-042](archives/DECISIONS-detail.md#d-042--publication-verrouillée--décision-humaine-du-2026-10-05) | En vigueur | Publication verrouillée : GitHub Actions désactivé, environnement `publication` protégé. |
| [D-043](archives/DECISIONS-detail.md#d-043--choix-de-létape-a-de-la-phase-2-ter--décision-humaine-du-2026-10-06) | En partie remplacée par D-086 | Phase 2 ter : FastAPI gardé en 0.141.1 (télémétrie) ; remplacé par 0.163.2 sans télémétrie (D-086). |
| [D-046](archives/DECISIONS-detail.md#d-046--keycloak-réservé-au-laboratoire--décision-humaine-du-2026-10-07) | En vigueur | Keycloak réservé au laboratoire ; pilote et production sur le fournisseur d'identité de l'établissement. |
| [D-047](archives/DECISIONS-detail.md#d-047--publication-des-ports-sur-une-seule-adresse--décision-humaine-du-2026-10-07) | En vigueur | Ports publiés sur la seule adresse `BIND_ADDRESS`. |
| [D-049](archives/DECISIONS-detail.md#d-049--secrets-du-laboratoire-jetables--décision-humaine-du-2026-10-07-risque-accepté-) | En vigueur | Secrets du laboratoire jetables (🟡) ; le pilote utilise des secrets neufs. |
| [D-051](archives/DECISIONS-detail.md#d-051--décisions-sur-le-compte-rendu-de-la-phase--disponibilité---décision-humaine-du-2026-10-07) | En vigueur | D-050 validée ; EXT-59 et EXT-54 acceptés ; tout ensemble de code nouveau va dans un module de `app/`. |
| [D-052](archives/DECISIONS-detail.md#d-052--décisions-sur-létape-a-de-la-phase--python---décision-humaine-du-2026-10-07) | En vigueur | Analyseur construit sur notre base (roue PyPI de Presidio), Python 3.14 dans les deux images. |
| [D-053](archives/DECISIONS-detail.md#d-053--mise-en-œuvre-de-la-phase--python---décisions-de-la-session-du-2026-10-07-à-valider-par-lhumain) | À confirmer | Mise en œuvre de la phase « Python » (`open` refusé par seccomp, `check_lock.py`, workflow). |
| [D-062](archives/DECISIONS-detail.md#d-062--décisions-sur-le-test-manuel-du-2026-10-13-et-reprise-après-cinq-semaines--décision-humaine-du-2026-11-29) | En vigueur | Reprise du 2026-11-29 : lot de sécurité des dépendances, Keycloak en HTTPS, plus de port 8080. |
| [D-063](archives/DECISIONS-detail.md#d-063--mise-en-œuvre-du-point-2-de-d-062-keycloak-en-https--décisions-de-la-session-du-2026-11-29-à-valider-par-lhumain) | À confirmer | Mise en œuvre de Keycloak en HTTPS (443, SNI, console restreinte). |
| [D-066](archives/DECISIONS-detail.md#d-066--phase--maintenance-de-sécurité--2026-12-18--choix-faits-pendant-la-phase) | En vigueur | Phase « maintenance de sécurité » : Python 3.14.11, images et paquets mis à jour. |
| [D-067](archives/DECISIONS-detail.md#d-067--décisions-sur-le-compte-rendu-de-la-phase--maintenance-de-sécurité---décision-humaine-du-2026-12-18) | En vigueur | Vulnérabilités restantes (EXT-72, EXT-73) acceptées en attendant l'amont ; mises à jour reportées à la fin du prototype, puis cadence mensuelle. |
| [D-085](archives/DECISIONS-detail.md#d-085--passe-finale-lot-6--correctifs-de-sécurité--choix-appliqués-2026-12-21-à-valider) | En vigueur (validée le 2026-12-22) | Lot 6 : correctifs de sécurité appliqués ; EXT-85 en 🟡. |

## Organisation, phases et pilote

Historique des phases : [`historique.md`](historique.md).

| # | État | Décision |
|---|---|---|
| [D-021](archives/DECISIONS-detail.md#d-021--priorité-et-ordre-des-phases--consignée-décision-humaine-du-2026-10-04) | En vigueur | Sécurité en priorité absolue ; ordre des phases ; pentest externe avant toute donnée réelle. |
| [D-025](archives/DECISIONS-detail.md#d-025--gestion-des-branches--consignée-décision-humaine-du-2026-10-04) | Remplacée par D-086, D-088 | Gestion des branches de la phase 2. |
| [D-041](archives/DECISIONS-detail.md#d-041--fin-de-la-phase-2-bis--décision-humaine-du-2026-10-05) | Exécutée | Fin de la phase 2 bis : API texte désactivée jusqu'à la phase 3, PKCE S256, phase 2 ter décidée. |
| [D-044](archives/DECISIONS-detail.md#d-044--décisions-sur-le-compte-rendu-de-la-phase-2-ter--décision-humaine-du-2026-10-06) | Exécutée | Décisions sur le compte rendu de la phase 2 ter : règle sur la lecture des secrets, cadence de maintenance. |
| [D-045](archives/DECISIONS-detail.md#d-045--préparation-du-pilote--liste-consignée-le-2026-10-06-décisions-humaines-à-prendre-sauf-mention) | Référence : dossier du pilote | Liste de préparation du pilote. **Référence vivante : [`preparation-pilote.md`](preparation-pilote.md)**, qui garde la numérotation des points (décision humaine du 2026-12-22). |
| [D-078](archives/DECISIONS-detail.md#d-078--passe-finale-du-prototype--plan-validé--décision-humaine-du-2026-12-20) | En vigueur | Passe finale du prototype : sept lots empilés, accords donnés d'avance. |
| [D-088](archives/DECISIONS-detail.md#d-088--branches-crochets-git-licence-journaux-entra-id-sans-p1-distribution-interne-décisions-humaines-du-2026-12-22) | En vigueur | Branches et crochets git (avance rapide seulement), licence, journaux, Entra ID sans P1, distribution interne. |
| [D-090](#d-090--rationalisation-de-la-documentation--décision-humaine-du-2026-12-22) | En vigueur | Rationalisation de la documentation (2026-12-22) : registres courts, archives, D-045 porté par le dossier du pilote. |
| [D-091](#d-091--limites-connues-faciles-à-lever-avant-le-pilote--décision-humaine-du-2026-12-22) | En vigueur | Exception à D-083 : avant le pilote, lever les limites faciles, mesurables et sérieuses (EXT-42, indices de noms des documents, EXT-41, EXT-40, une partie d'EXT-85). |
| [D-092](#d-092--une-zone-demandée-et-non-appliquée-bloque-la-génération--masquage-manuel-des-docx-et-csv--décision-humaine-du-2026-12-22) | En vigueur | Une zone demandée et non appliquée bloque la génération, jamais ignorée (EXT-89) ; masquage manuel des DOCX et CSV avant le pilote (lot `feat/masquage-manuel`). |

## Texte complet des décisions depuis le 2026-12-22

### D-090 — Rationalisation de la documentation — décision humaine du 2026-12-22

- **Contexte** : des dizaines de documents (comptes rendus de phase, captures, décisions jusqu'à D-089, constats) rendaient le projet
  difficile à découvrir pour une DSI, un RSSI, une DPO, un pentesteur ou un futur mainteneur, et les `CLAUDE.md` longs à relire.
- **Décision** (proposition de l'étape A validée, avec les réponses de l'humain) :
  1. Rien n'est supprimé : ce qui ne sert plus au quotidien va dans `docs/archives/` par `git mv`, tel quel, avec un index
     ([`archives/README.md`](archives/README.md)). Une information à un seul endroit ; les autres documents y renvoient.
  2. Nouveaux documents de synthèse : [`architecture.md`](architecture.md), [`historique.md`](historique.md) ; registres courts des
     décisions (ce fichier) et des constats ([`FINDINGS.md`](FINDINGS.md)), texte complet en archive.
  3. **D-045** : la référence devient le dossier de préparation du pilote ([`preparation-pilote.md`](preparation-pilote.md)), qui garde
     la numérotation des points (« D-045 point 29 » reste valable) ; une seule copie vivante, le texte d'origine en archive.
  4. Les futurs comptes rendus s'écrivent directement dans `docs/archives/comptes-rendus/`, avec une ligne dans `historique.md`.
  5. Script de liens versionné (`tools/check-doc-links.py` dans chaque dépôt), lancé par la vérification habituelle (suite serveur,
     `tools/run.sh check` de l'extension) : aucun lien cassé, y compris depuis le code et les tests.
  6. Bilinguisme FR/EN réservé aux documents destinés à l'extérieur (README, contrat d'API, guides de déploiement et d'administration,
     dossier du pilote, périmètre du pentest, notes aux agents et à la DPO, guides utilisateur, sécurité) ; les traductions anglaises
     de documents internes sont archivées ; version anglaise du périmètre du pentest créée.
  7. Accord explicite (`CLAUDE.md` §9) pour corriger seulement le chemin des documents déplacés dans des commentaires, fichiers
     `docker-compose.rollback-*` compris ; aucun changement de comportement.
  8. D-079, D-080 (2026-12-21), D-081 (2026-12-21) et D-085 (2026-12-22) sont validées ; D-053, D-055 et D-063 restent à confirmer.
- **Alternatives écartées** : supprimer les documents anciens (perte de l'historique hors de git) ; garder les comptes rendus à la
  racine de `docs/` (illisible) ; tout traduire (coût de maintenance sans lecteur).
- **Conséquences** : `CLAUDE.md` raccourcis, renvoyant à `architecture.md`, aux registres et aux guides ; les liens des archives sont
  vérifiés comme les autres.

### D-091 — Limites connues faciles à lever avant le pilote — décision humaine du 2026-12-22

- **Contexte** : la passe de détection est reportée après le pilote (D-083). Exception : les limites connues **faciles** à lever
  (moins d'une demi-journée chacune), **mesurables** avec les bancs existants et dont l'oubli a des **conséquences sérieuses**.
  Garde-fous : corpus principal ≥ 0,953, secrets 21/21, zones sans perte, 8 cas web ; coût en fausses alertes mesuré ; API texte
  inchangée au-delà de ce qui est mesuré. Étude : compte rendu de la phase (`archives/comptes-rendus/limites-faciles-report.md`).
- **Décision** (sélection validée, dans cet ordre) :
  1. **EXT-42** : reconnaisseurs de secrets dans tous les flux (D-028 réalisée) ; un secret masqué en partie compte comme non couvert ;
     jeton coupé par un retour à la ligne dans un PDF vérifié après le point 3, sinon recherche sur le bloc sans retours à la ligne si
     cela tient dans l'estimation.
  2. **Indices de noms dans le flux documents** (D-065) ; fausses alertes par page mesurées sur des documents de 10 pages et plus.
  3. **EXT-41** : retours à la ligne internes à un bloc PDF joints pour l'analyse ; test sur le fichier final, cellules de tableau
     voisines comprises.
  4. **EXT-40** : un seul en-tête reconnu dans un CSV ou un tableau DOCX : les deux lectures appliquées.
  5. **EXT-85** en partie : texte de la couleur du fond et texte presque invisible (gris très clair sur blanc) ; métadonnées TIFF
     (TIFF à plusieurs pages : seule la page affichée reste) et JPEG 2000. EXT-85 reste 🟡, réduit à l'EMF et au masque de transparence.
- **Écartés** : EXT-32 après le pilote (remesuré après le point 2, pour le dossier) ; images de moins de 7 mm inchangées ; ajout d'un
  terme à masquer hors de ce lot (D-092).
- **Règle de conduite** : un commit par point, tests d'abord, mesure avant et après ; garde-fou en baisse ou estimation nettement
  dépassée : retour arrière pour ce point, consigné.
- **Validation** : lot `feat/limites-faciles` validé et fusionné le 2026-12-23 (décision humaine). Le long jeton coupé par un retour
  à la ligne dans un PDF reste une limite connue, avec EXT-32, pour après le pilote.

### D-092 — Une zone demandée et non appliquée bloque la génération ; masquage manuel des DOCX et CSV — décision humaine du 2026-12-22

- **Contexte** : `_apply_manual_redactions` gardait `manual_zones[:200]` alors que `MAX_MANUAL_ZONES` vaut 500 : les zones 201 à 500
  d'un PDF étaient ignorées en silence (EXT-89).
- **Décision** :
  1. **Règle générale** : une zone (ou une image) que l'agent a demandé de masquer et qui n'est pas appliquée **bloque la génération
     avec un message** ; elle n'est jamais ignorée. Les refus ont lieu avant que le travail quitte la file (l'agent corrige et
     génère à nouveau). Correctif d'EXT-89, reproduit d'abord par un test sur le fichier final ; autres troncatures et poursuites
     silencieuses du même genre cherchées et corrigées (web et API).
  2. **Masquage manuel des DOCX et CSV avant le pilote**, lot séparé `feat/masquage-manuel`, après `feat/limites-faciles` : l'agent
     sélectionne un texte dans la page de révision ; toutes ses occurrences dans le document sont masquées, leur nombre affiché,
     annulation possible ; web et extension. Le terme n'apparaît ni dans les journaux ni dans l'audit (nombre seulement). **Accord
     donné** pour le changement du contrat d'API. Les PDF et les images gardent le rectangle ; l'ajout d'un terme pour eux reste au
     backlog. Estimation et plan court présentés avant la mise en œuvre.
  3. **Plan validé le 2026-12-23** (environ 3 jours), avec ces précisions :
     - d'abord, les 3 noms encore exposés en variantes Unicode : défaut corrigé s'il vient de la mise en œuvre (une demi-journée au
       plus), sinon consigné (EXT-90) ;
     - **une seule logique de recherche, côté serveur** : les occurrences montrées à l'agent sont exactement celles masquées dans le
       fichier final ; le terme passe dans le corps de la requête, jamais dans l'URL ;
     - correspondance par `text_normalization` (espaces insécables, caractères invisibles, accents décomposés), sans tenir compte
       de la casse ni des accents ; mots entiers par défaut (« Ali » ne masque pas « qualité ») ; `_`, `-`, l'apostrophe et la
       ponctuation sont des limites de mot ;
     - révision : chaque occurrence surlignée ; l'agent peut en décocher une ou annuler le terme entier ;
     - terme présent dans un graphique ou un SmartArt conservé : confirmation d'EXT-83 ; rappel à l'agent que les images du
       document ne sont pas couvertes ;
     - les termes disparaissent avec le reste (D-015) : rien sur disque, ni dans la console, les journaux ou les messages d'erreur ;
     - erreur 500 `redaction_incomplete` : l'agent voit un message clair et ne perd pas son travail de révision.
  4. **Réalisé le 2026-12-23** (lot `feat/masquage-manuel`, serveur et extension) : module `manual_terms.py` ; routes
     `POST /api/terms/{job_id}` (routeur Traefik dédié `app-terms`, accord du 2026-12-23) et `POST /api/v1/documents/{job_id}/terms` ;
     drapeau `ENABLE_MANUAL_TERMS`, désactivé par défaut. **Écart avec l'accord** : le routeur `app-terms` n'a pas `doc-auth-errors`,
     comme `app-cancel` : la page appelle la route par `fetch` et doit recevoir le vrai 401 ou 403, pas une redirection vers la
     connexion. Le contrat garde `api_version` 1.0 (D-041, avant la première publication). Compte rendu :
     `archives/comptes-rendus/masquage-manuel-report.md`.
  5. **Lot validé le 2026-12-23, écarts compris** (décision humaine), avec quatre compléments avant la fusion, réalisés le même jour :
     - `ENABLE_MANUAL_TERMS=true` fixé par le guide de déploiement du pilote (FR/EN) et vérifié dans les contrôles avant ouverture ;
       le drapeau reste désactivé par défaut ;
     - **aucun refus pour fréquence** : un nom peut revenir des centaines de fois et un document accepté à l'analyse n'est jamais
       bloqué ; toutes les occurrences sont masquées, les `MAX_TERM_OCCURRENCES_SHOWN` (2 000) premières surlignées une à une
       (stockage compact, index construit dans le processus fils de l'analyse ; coût mesuré, `manual_terms_cost.py`) ; conduite de
       l'agent en cas de refus dans le dossier du pilote §6 ;
     - **clavier** : zones détectées, zones des PDF et images, zones tracées et occurrences se prennent au clavier (focus visible,
       Entrée ou Espace, état annoncé), web et extension ; restent à la souris le tracé d'un rectangle et le décochage séparé d'une
       occurrence située dans une zone (elle suit la zone) : accessibilité (RGAA) ajoutée au dossier du pilote, à voir avec la DSI ;
     - test du JavaScript des pages de révision versionné (`benchmarks/e2e/web_review_page.sh`, Chromium de l'image Playwright
       épinglée, piloté par le protocole DevTools, sans dépendance).
     Aucun chiffre de détection n'est présenté comme une garantie dans le dossier du pilote : mesuré sur un corpus synthétique ayant
     servi à régler les règles.

### D-093 — Documents longs : plafond relevé en corrigeant la cause — décision humaine du 2026-12-23, mise en œuvre à valider

- **Contexte** : le plafond de 60 000 caractères (environ 21 pages denses ou 13 pages numérisées) est trop restrictif pour un usage
  hospitalier. **Décision humaine (2026-12-23)** : exception au gel des fonctionnalités ; le lot `perf/pdf-longs` relève le plafond en
  corrigeant la cause, sans changer la détection ; cibles : 100 pages de texte dense et 50 pages numérisées, sans bloquer les autres
  agents. Le profil (compte rendu `perf-pdf-longs-report.md`) situe le temps dans notre code, pas dans l'analyseur : rectangles des
  détections reconstruits pour chaque nom, variante et page (passe 2), détections identiques multipliées (k² pour une valeur écrite
  k fois sur une page), toutes les paires d'une page comparées au regroupement, une page de texte refaite à chaque `search_for`.
- **Décision (mise en œuvre)** :
  1. **Même résultat, sans travail répété** : page de texte réutilisée (drapeaux de `search_for`), rectangles placés indexés par page,
     filtre exact avant le test de couverture, regroupement par bandes ; une détection par page, rectangle, type et clé de groupe,
     les copies comptées dans son poids (`weight`), lu par `_zone_summary` (décompte par zone de l'audit inchangé). Aucun appel à
     `search_for` écarté. Zones, membres, groupes et statuts identiques sur les 34 cas du banc `pdf_long_bench.py` (comparaison sans
     l'ordre, qui changeait déjà d'une exécution à l'autre, EXT-92).
  2. **Analyses en file hors du fil documents** : chacune attend sur son propre fil ; `MAX_CONCURRENT_ANALYSES` (1 par défaut, une par
     agent au plus) ; progression « page X sur Y » et attente affichées sur la page web et dans l'extension (`?progress=1`, champ
     ajouté seulement sur demande : une extension qui ne le demande pas reçoit la réponse d'avant) ; annulation inchangée.
  3. **Plafonds** (accord donné d'avance pour `docker-compose.yml` et les `env.*.example`) : coût d'un PDF 400 000 caractères, page
     numérisée 8 000 (50 au plus), `MAX_DETECTION_SECONDS` 300, `MAX_PDF_PAGES` 120, `MAX_UPLOAD_MB` 50 (Traefik 52 Mo),
     `JOB_REVIEW_TTL_SECONDS` 3 600 ; service `app` à 2 CPU et 2 Go ; `OMP_THREAD_LIMIT=1` (EXT-91). Le refus à l'entrée et le refus à
     l'échéance proposent de découper le document ; jamais de résultat partiel (le processus fils est tué, aucun travail n'est gardé).
  4. Inchangés après vérification : `FILE_TTL_SECONDS` (180 s après la génération, qui prend 14 s pour 100 pages denses),
     `MAX_MANUAL_ZONES` (500) et `MAX_EXCLUDED_IDS` (2 000), dont le corps de génération de l'API (79 Kio au pire, calculé) tient dans le plafond de 128 Kio, délais de
     l'extension (aucun délai global pendant l'analyse ; identifiant gardé 15 min, au-delà de 310 s).
- **Alternatives écartées** : lecture OCR de plusieurs pages en parallèle dans une même analyse (mesurée : ×0,99 sur 1 CPU, ×1,99 sur
  2 ; le second CPU sert mieux deux analyses d'agents différents, sans complexité de plus) ; priorité aux documents courts (la taille
  n'est connue qu'une fois le PDF ouvert, dans le fils ; une analyse par agent et deux à la fois suffisent, mesuré) ; plafond compté en
  valeurs détectées (après correctif, le coût suit le texte et les pages numérisées) ; cache des recherches répétées (10 % seulement de
  répétitions exactes) ; écarter une recherche quand le texte extrait ne contient pas le nom (pas de preuve d'équivalence : césures,
  ligatures).
- **Conséquences** : dense 100 pages en 44 s et 50 pages numérisées en 134 s à travers la chaîne ; finalisation d'un dense de 100
  pages en 13,6 s, encore sur le fil documents (EXT-93). Mémoire de l'app au plus 404 Mio mesurés.
- **À valider par l'humain** : `MAX_CONCURRENT_ANALYSES` reste à 1 par défaut (règle du drapeau désactivé, CLAUDE.md §3), 2 recommandé
  au pilote ; la détection pondérée change le nombre de détections écrit dans le journal (`%d détection(s)`), pas les zones ni l'audit ;
  `OMP_THREAD_LIMIT=1`.
- **Validé par l'humain le 2026-12-24** : lot validé ; `MAX_CONCURRENT_ANALYSES` 1 par défaut, 2 au pilote et au laboratoire ; ligne
  « Ressources » de `CLAUDE.md` mise à jour ; EXT-93 accepté pour le pilote. Compléments avant la fusion : D-094.

### D-094 — Compléments de perf/pdf-longs avant fusion — décisions humaines du 2026-12-24

- **Contexte** : lot perf/pdf-longs validé (D-093) ; avant la fusion, l'humain demande (2026-12-24) de qualifier EXT-94, de mesurer le
  pire cas mémoire du conteneur `app`, de garantir l'équité des places d'analyse, de stabiliser l'ordre de la passe 2 si une ligne
  suffit (EXT-92), de signaler à la DPO la révision gardée 1 h, de revérifier le dimensionnement et de rendre `MAX_PENDING_JOBS` réglable ;
  puis, le même jour : taille cible portée à **4 Go, 4 CPU et 3 analyses simultanées**, mesurée plus tard sur la VM agrandie ;
  `MAX_PENDING_MB` prudent et **provisoire** d'ici là ; mémoire non rendue à expliquer ou corriger ; plafond au coût réel d'un document ;
  EXT-93 (génération dans un processus séparé) et EXT-92 traités avant la fusion.
- **Décision (mise en œuvre)** :
  1. **Images DOCX (EXT-94)** : l'ancien attribut VML `o:relid` compte comme une référence (une telle image disparaissait du fichier
     final depuis D-082) ; une image liée au document mais affichée nulle part n'est plus proposée à la révision, son retrait (voulu,
     D-082 : invisible dans Word) est signalé à l'agent (page web, `hidden_images` de l'API, onglet Documents). `e2e-lab` de
     l'extension contrôle le contenu des fichiers finaux et échoue avec lui.
  2. **Équité** : une analyse par agent à la fois (inchangé) ; une place libérée va à l'agent servi le moins récemment, puis au
     document le plus ancien.
  3. **Mémoire** : `MAX_PENDING_MB` compte ce que chaque document en attente garde dans le processus `app` (fichier, détections,
     zones, page de révision, objets parcourus une fois chacun) ; une analyse en cours réserve deux fois son fichier (mesuré : aucune
     autre copie dans le parent). Refus à l'entrée (503, « Réessayez dans quelques minutes »), jamais une révision retirée. Valeur
     **provisoire** de 200 Mo. Mémoire non rendue (618 Mo après suppression de tous les documents) : cache d'images décodées de
     MuPDF, rempli par les aperçus du fil documents et jamais réutilisé ; vidé après chaque travail du fil documents.
  4. **`MAX_PENDING_JOBS`** réglable dans `docker-compose.yml` (20 par défaut, au moins 1).
  5. **EXT-92** : `_name_variants` renvoie ses variantes triées ; ordre identique entre deux graines de hachage sur les 35 cas du
     banc, zones identiques à celles d'avant le tri.
  6. **EXT-93** : génération sur un fil de génération (`MAX_CONCURRENT_ANALYSES` à la fois), son travail dans un processus fils tué à
     `MAX_DETECTION_SECONDS` ; tout échec rend la révision et ne laisse aucun fichier partiel ; fichier final identique.
- **Alternatives écartées** : réduire la marge mémoire sous 25 % (refusé par l'humain) ; retirer un document en attente pour faire de
  la place (une révision en cours n'est jamais perdue) ; plafond en nombre de documents seulement (un document de 50 Mo et un de
  50 Ko n'ont pas le même coût).
- **Conséquences** : le fil documents ne sert plus qu'aux aperçus et aux recherches de termes ; jusqu'à `MAX_CONCURRENT_ANALYSES`
  analyses et autant de générations peuvent tourner à la fois (processus fils, mémoire **à mesurer** sur la taille cible) ; un
  agent dont la génération échoue garde sa révision ; un document refusé faute de place l'est avant tout envoi à l'analyse.
- **À mesurer sur la VM agrandie** : pire cas mémoire (documents en révision, 3 analyses, générations), valeur définitive de
  `MAX_PENDING_MB`, dimensionnement de la machine.
- **Validé par l'humain le 2026-12-24** : lot `perf/pdf-longs` validé, D-094 comprise, et fusionné ; ligne de `CLAUDE.md` de
  l'extension sur `check_final_document.py` (lancé désormais par `e2e-lab`) validée. Les mesures sur la VM agrandie restent à faire.

### D-095 — Répartir le traitement sur plusieurs VM — décision humaine du 2026-12-24, étude

- **Décision humaine (2026-12-24)** : l'outil doit pouvoir servir 50 agents en même temps et grandir en ajoutant des VM ; exception
  au gel des fonctionnalités, avant le pentest, car elle change l'architecture à auditer. Objectif : la capacité, pas la reprise sur
  panne (les relectures d'une VM qui tombe sont perdues, les autres agents continuent) ; ni Redis ni stockage partagé. Une VM d'entrée
  (Traefik, oauth2-proxy), seule exposée ; N VM de traitement (`app` et son analyseur), jamais joignables par les agents ; N = 1 par
  défaut, comportement actuel.
- **Réponses de l'humain à l'étude (2026-12-24)** :
  1. quotas par VM, avec le maximum réel par agent documenté ;
  2. deux familles de services Traefik à étudier : dépôts (contrôle de santé interne, en échec si la VM est pleine ou en vidange) et
     documents existants par VM (`/health`) ; message clair sur le web et dans l'extension quand toutes les VM sont pleines ; routes de
     santé jamais exposées aux agents ;
  3. TLS mutuel terminé par un Traefik local sur chaque VM ; limites de débit comptées une seule fois ; secret de passerelle toujours
     vérifié par `app` ;
  4. audit : les journaux locaux font foi, avec l'identifiant de la VM sur chaque ligne ; collecte par l'outil de l'établissement ;
  5. comparaison avec une seule VM plus grande pour la pointe de 50 agents (coût, limites, effet sur le pentest).
- **Suite** : l'étape B (mise en œuvre) ne commence qu'après les mesures sur la VM agrandie (4 CPU, 4 Go, 3 analyses) et la
  validation de l'humain. L'étude est remise à l'humain ; elle sera versée au dépôt avec la mise en œuvre.

### D-096 — Dimensionner une VM pour 50 agents — décisions humaines du 2026-12-24

- **Décision humaine (2026-12-24)** : mesurer d'abord une seule VM bien dimensionnée (8 vCPU, 16 Go) ; le multi-VM (D-095, étape B)
  ne commence que si la mesure montre qu'il est nécessaire, et après validation. Objectif : 95 % des documents de 10 pages prêts en
  moins de 60 s à la pointe, aucun refus au débit moyen, prompts sous 1 s. Mesures à 4 CPU validées le même jour.
- **Mesures** (`benchmarks/load/`, laboratoire, 50 agents ; débit moyen, puis pointe à trois fois ce débit pendant 15 minutes) :

  | `app` | Document de 10 pages prêt, 95e centile : moyen, pointe | Dépôts refusés (503) : moyen, pointe | Prompts, 95e centile : moyen, pointe | Mémoire maximale à la pointe |
  |---|---|---|---|---|
  | 4 CPU, 4 Go, 3 analyses, 400 Mo | 14,9 s, 150 s | 0, 56 | 2,2 s, 11,1 s | 1 671 Mio |
  | 6 CPU, 8 Go, 5 analyses, 1 000 Mo | 15,7 s, 49,5 s | 0, 0 | 2,2 s, 13,3 s | 2 091 Mio |

  Prompts lents dans les deux tailles : les aperçus bloquent `app` (EXT-95), pas le nombre de CPU. L'analyseur n'est pas le goulot
  (0,2 CPU). Ces mesures précèdent les correctifs EXT-95 à EXT-98.
- **Plafonds retenus**, 25 % de la mémoire restant libre dans le pire cas (documents en révision, analyses et générations de scans
  couleur de 50 pages, 47,8 Mio chacun, socle après usage compris) :

  | Mémoire d'`app` | `MAX_CONCURRENT_ANALYSES` | `MAX_PENDING_MB` | `MAX_PENDING_JOBS` | Pire cas mesuré | Limite des 75 % |
  |---|---|---|---|---|---|
  | 4 Go | 3 | 400 | 150 | 2 727 Mio | 3 072 Mio |
  | 8 Go | 5 | 1 000 | 150 | 5 092 Mio | 6 144 Mio |

  À 4 Go, le plafond de 400 Mo a probablement retenu la troisième analyse jusqu'à la fin des générations (calcul, non journalisé) :
  il borne donc lui-même le pire cas. `MAX_PENDING_JOBS` : 150 documents ouverts ensemble observés à la pointe.
- **Valeurs par défaut inchangées** (2 CPU, 2 Go, 1 analyse, 20 documents, 200 Mo) : `APP_CPUS`, `APP_MEMORY`, `ANALYZER_CPUS`,
  `ANALYZER_MEMORY` et `ANALYZER_WORKERS` les rendent réglables.
- **Alternatives écartées** : un second analyseur (0,2 CPU utilisé, il n'apporterait rien) ; réduire la marge mémoire sous 25 %
  (refusé, D-094).

### D-097 — Quatre correctifs de charge (EXT-95 à EXT-98) — décisions humaines du 2026-12-24

- **Décision humaine (2026-12-24)** : corriger les quatre défauts trouvés par le test de charge avant de conclure sur le
  dimensionnement ; les limites par adresse des routes web authentifiées peuvent être relevées à la pointe de 50 agents, celle par
  utilisateur restant la protection ; page de connexion et routes sans authentification inchangées.
- **EXT-95, aperçus** : chaque page est rendue par un processus fils (`document_worker`, sous seccomp), `MAX_CONCURRENT_PREVIEWS` à la
  fois (2). Comparaison sur une page numérisée en couleur, PNG de mêmes pixels :

  | Option | Durée par page | Reste du processus bloqué |
  |---|---|---|
  | Avant : rendu et PNG par MuPDF dans `app` | 434 ms | 376 ms d'affilée (PNG), 62 ms (rendu) |
  | Compression seule plus rapide (Pillow, niveau 1) dans `app` | 180 ms | 61 ms, le rendu gardant le verrou |
  | **Retenu : processus fils et Pillow niveau 1** | ~240 ms, deux à la fois | **4 ms** (`/health`, serveur réel) |

  PNG gardé (contrat de l'API) ; fichier 13 % plus gros. Un aperçu de page de texte prend ~100 ms au lieu de ~50. Les autres étapes
  (dépôt, analyse, lecture de la révision, génération, termes, DOCX, CSV) ne bloquent jamais plus de 22 ms (`blocking_probe.py`).
- **EXT-96, file** : l'équité de D-094 décide tant que personne n'attend depuis plus de 30 s ; au-delà, le plus ancien passe d'abord.
- **EXT-97, adresse commune** : dépôts, générations et annulations 45 par minute et par adresse (50 d'avance), aperçus 200 (500
  d'avance). Par agent : 5 par minute (10 d'avance) inchangé ; aperçus 120 (150 d'avance), limite **ajoutée**, car seule l'adresse les
  bornait.
- **EXT-98, réponses 502** : `uvicorn --timeout-keep-alive 100`, Traefik gardant une connexion inactive 90 s. Reproduit
  (`keepalive_probe.sh`) : 27 réponses 502 sur 540 avec 5 s quand `app` se fige par moments, 0 avec 100 s.
- **Mesures avec les correctifs** (même profil que D-096) :

  | `app` | Document de 10 pages prêt, 95e centile : moyen, pointe | Refus (503) : moyen, pointe | Prompts, 95e centile : moyen, pointe | Réponses 502 |
  |---|---|---|---|---|
  | 4 CPU, 4 Go, 3 analyses, 400 Mo | 15,1 s, 192 s | 0, 92 | 0,05 s, 0,10 s | 0 |
  | **6 CPU, 8 Go, 5 analyses, 1 000 Mo** | **12,1 s, 40,3 s** | **0, 0** | **0,05 s, 0,14 s** | **0** |

- **Taille retenue pour 50 agents : 6 CPU, 8 Go, 5 analyses** sur une VM de 8 vCPU et 16 Go, la plus petite des deux qui tient
  l'objectif. Pire cas mémoire avec les aperçus : 5 237 Mio pour une limite de 6 144 (à 4 Go : 2 724 mesurés sans aperçus, environ 2 980 estimés avec, limite de 3 072). La pointe de 50 agents est proche du débit
  maximal (175 pages par minute pour environ 180 demandées).
- **File** : à 4 CPU en pointe, presque tout document attend plus de 30 s, la file revient donc à l'ordre d'arrivée : attente maximale
  de 927 s à 191 s, mais 95e centile de 150 s à 192 s.
- **Alternatives écartées** : aperçu en JPEG (contrat PNG, pertes sur le texte) ; faire renvoyer les POST par Traefik (un dépôt ou une
  génération pourrait être fait deux fois) ; servir la file par ordre d'arrivée seulement (un agent la remplirait).
