# Dossier de préparation du pilote

État au 2026-12-22 (dernière mise à jour), fin de la passe finale du prototype. Ce dossier est la **référence de D-045**
(décision humaine du 2026-12-22) : il en reprend les points **par interlocuteur**, ce qu'il faut décider ou vérifier, et pourquoi. Le numéro
entre parenthèses est celui du point de D-045 (« D-045 point 29 » reste valable) ; les points réglés ou sans objet sont au §10. Texte
d'origine de D-045 : [`archives/DECISIONS-detail.md`](archives/DECISIONS-detail.md#d-045--préparation-du-pilote--liste-consignée-le-2026-10-06-décisions-humaines-à-prendre-sauf-mention). Installation : [`deploiement-pilote.md`](./deploiement-pilote.md).
Version anglaise : [`pilot-preparation.md`](./pilot-preparation.md).

**Règle** : aucune donnée réelle avant le pentest et la levée des points marqués **Bloquant**.

## 1. Ce que le pilote met en service

Un serveur obfusk8 (documents et API texte), sans accès à Internet, derrière le fournisseur d'identité de l'établissement ; une extension
pour Edge et Chrome, éventuellement Firefox ESR. Keycloak et les comptes de test restent au laboratoire (D-046).

## 2. DSI

| À décider ou à vérifier | Pourquoi | Bloquant |
|---|---|---|
| Inscrire l'application dans Entra ID, **une seule inscription** pour le serveur et l'extension (4, 24) | Chez Entra ID, l'identifiant d'un agent change d'une application à l'autre : deux inscriptions donneraient deux pseudonymes par agent, donc deux quotas et deux traces | **Oui** |
| Jetons en version 2 ; courriel vérifié ; groupe autorisé en GUID ; **seuls les groupes affectés à l'application** émis (`groupMembershipClaims: "ApplicationGroup"`) ; horloge synchronisée (NTP) sur le serveur (5) | Le serveur vérifie quel client a obtenu le jeton (`EXTENSION_ALLOWED_AZP`) ; un compte sans courriel est refusé. Au-delà de 200 groupes, Entra ID retire les groupes du jeton (débordement) : le groupe autorisé et celui de l'audit (`AUDIT_ADMIN_GROUPS`) n'y figureraient plus. **Condition : licence Entra ID P1 ou P2** (affectation de groupes à une application) ; sans elle, repli ci-dessous. Ce réglage ne suit pas l'appartenance indirecte : affecter les deux groupes à l'application, agents membres directs. Une horloge décalée fait refuser des jetons valides (dates d'émission et d'expiration) | **Oui** |
| Accès sortant réservé à oauth2-proxy, vers le seul fournisseur d'identité (4) | Le reste de la pile n'a aucun accès à Internet ; ce réseau n'est pas encore conçu | **Oui** |
| Certificat de l'établissement (7) | Celui du laboratoire n'est reconnu que par la VM de test | **Oui** |
| Machine : **8 vCPU et 16 Go pour 50 agents** (D-097, mesuré) ; nombre d'agents (11, 17) | Mesuré à la pointe de 50 agents : 95 % des documents de 10 pages prêts en 40,3 s, aucun refus, prompts sous 0,2 s. Pour 20 agents, 6 vCPU et 8 Go (**extrapolé**) ; pour 100 agents avec une pointe, une seule machine de cette taille ne suffit pas (**extrapolé**). Réglages : tableau « Dimensionnement » du [guide de déploiement](deploiement-pilote.md) | **Oui** |
| **Test manuel sous Edge** (jamais fait) : parcours complet, mode forcé ; installation forcée hors boutique sur un poste joint seulement à Entra ID (38) | Edge est la cible principale, avec Chrome ; seul Chromium a été testé à la main | **Oui** |
| Verrouillage du poste (`Win + L`) signalé à l'extension sous Windows (27) | Il efface le travail et la connexion ; sous Linux et Firefox, seul le délai d'inactivité agit | **Oui** |
| Distribution de l'extension par **hébergement interne** : paquet signé avec la clé de l'établissement, manifeste de mise à jour interne, installation forcée (`ExtensionInstallForcelist`) ; identifiant listé dans `EXTENSION_ALLOWED_ORIGINS` | Le serveur n'accepte que des extensions listées exactement | **Oui** |
| **Garde et sauvegarde de la clé de signature de l'extension** | Elle fixe l'identifiant de l'extension, listé dans `EXTENSION_ALLOWED_ORIGINS` et dans l'URI de redirection d'Entra ID (`<identifiant>.chromiumapp.org`). La perdre change l'identifiant : nouvelle installation sur tous les postes, configuration du serveur et d'Entra ID à refaire | **Oui** |
| Renouvellement silencieux du jeton pendant une journée (26) | Non vérifié avec Entra ID | Non |
| L'installation forcée empêche-t-elle l'agent de retirer l'accès à un site ? (35) | Sinon le contrôle s'arrête sur ce site ; l'extension le signale et le journalise | Non |
| Presse-papiers : historique et synchronisation désactivés (20) | Un texte restauré puis copié y resterait | Non |
| Postes partagés : délai d'inactivité raccourci, verrouillage automatique (22, 32), `prompt=login` (23) | Le délai par défaut est de 60 min | Selon le parc |
| Firefox (33, 34) : test manuel sous ESR, signature, Gemini et Copilot en mode forcé | Cible secondaire, validée par tests automatiques seulement ; un document caviardé est bloqué sur Gemini et Copilot | Si le pilote l'inclut |
| Sauvegardes : journal d'audit, configuration, secrets (9) | Aucune sauvegarde automatique n'est fournie | Non |

**Sans licence P1 : repli proposé, à valider au laboratoire puis sur le tenant de l'établissement.** Des **rôles d'application** au
lieu des groupes : deux rôles dans l'inscription (par exemple `Obfusk8.Utilisateur` et `Obfusk8.Audit`), attribués **utilisateur par
utilisateur** ; Entra ID les émet dans la réclamation `roles` du jeton d'identité et du jeton d'accès. oauth2-proxy :
`oidc_groups_claim = "roles"`, `allowed_groups = ["Obfusk8.Utilisateur"]` ; serveur : `AUDIT_ADMIN_GROUPS=Obfusk8.Audit`. N'émettre
**aucune** réclamation de groupes (`groupMembershipClaims` vide). Le contrôle n'est pas assoupli : correspondance exacte, refus par
défaut, un agent sans rôle n'entre pas.
- **Vérifié** (Microsoft Learn et code d'oauth2-proxy v7.15.6, le 2026-12-22) : l'affectation de **groupes** exige P1 ou P2 ;
  `roles` est émis dans les deux jetons ; oauth2-proxy remplit les groupes de la session avec la réclamation nommée par
  `oidc_groups_claim` (défaut `groups`) et compare `allowed_groups` à ces groupes. En cas de débordement de groupes, le fournisseur
  `entra-id` interroge Microsoft Graph : sans accès sortant vers Graph, la connexion échoue (refus, jamais d'ouverture). Ne pas ouvrir
  cette sortie.
- **Vérifié au laboratoire avec Keycloak** (2026-12-22, D-089 ; client temporaire, rôles dans une réclamation `roles`, oauth2-proxy
  v7.15.6 jetable avec `oidc_groups_claim = "roles"`) : sans rôle, ou avec un rôle étranger seulement, connexion **refusée** (retour
  403, `/oauth2/auth` 401) ; avec le rôle utilisateur, accès accordé et `X-Auth-Request-Groups` porte les rôles
  (`obfusk8-utilisateur,obfusk8-audit`) ; `/api/audit` (`AUDIT_ADMIN_GROUPS=obfusk8-audit`) ne reconnaît que le compte qui a le rôle
  d'audit.
- **À vérifier avec la DSI** (D-045 point 37) : l'attribution d'un rôle à un **utilisateur** sans P1 sur le tenant de l'établissement ;
  le parcours du jeton de l'extension avec `roles`.
- **Coût** : chaque agent est attribué à la main (ou par script), sans groupe ; à prévoir dans la procédure d'arrivée et de départ.

**Accessibilité (RGAA), à voir avec la DSI.** Corrigé le 2026-12-23 : dans les pages de révision web et l'onglet Documents, chaque zone
détectée, chaque occurrence d'un texte ajouté et chaque zone tracée se prend au clavier (focus visible, Entrée ou Espace, état
annoncé). **Reste à la souris** : tracer un rectangle sur un PDF ou une image, et décocher séparément une occurrence située dans une
zone détectée (au clavier, elle suit la zone). Aucun audit RGAA n'a été fait : à décider avec la DSI (audit, ou dérogation pour le
pilote et poste adapté pour un agent qui en a besoin).

## 3. DPO

| À décider ou à vérifier | Pourquoi | Bloquant |
|---|---|---|
| Analyse d'impact et base légale du pilote | Données de santé ; hors de la portée du projet | **Oui** |
| Journal des événements de sécurité : durée (30 jours par défaut), accès, information (36) | Il rattache des contournements à un agent. Note proposée : [`note-agents-evenements.md`](./note-agents-evenements.md) | **Oui** |
| Conservation des journaux et de l'audit (25) | Les journaux d'oauth2-proxy contiennent encore l'identité dans quelques refus (ci-dessous, EXT-70) | **Oui** |
| **Document en révision gardé 1 h au lieu de 10 min** (`JOB_REVIEW_TTL_SECONDS` 3 600, D-093) | Relire 100 pages prend plus de 10 min ; pendant cette heure, le document d'origine (non caviardé) reste dans la mémoire du serveur, effacé à la génération, à la suppression ou à l'échéance | **Oui** (à signaler) |
| Audit des documents : consultation réservée au groupe d'administrateurs `AUDIT_ADMIN_GROUPS` (D-086), fermée si aucun groupe n'est désigné | Désigner ce groupe (qui consulte l'audit, et pourquoi) | **Oui** |
| Limites de détection à dire aux agents (8, section 6) | Une valeur non détectée part si l'agent ne la voit pas | **Oui** |
| Visages, signatures, tampons : non détectés (31) | Une image sans texte n'est générée qu'après confirmation de l'agent | À discuter |

**Ce que journalise oauth2-proxy** (gabarits d'EXT-67 ; journal du laboratoire relu le 2026-12-22, 2 050 lignes) :
- **connexion réussie** : une ligne `[AuthSuccess]` (adresse du client, identifiant de requête, heure), puis une ligne par requête
  (adresse, identifiant de requête, heure, hôte, méthode, chemin, statut, taille, durée). **Aucun identifiant de l'agent** ;
- **connexion refusée** : groupe non autorisé, une ligne `[AuthFailure]` sans identité ; refus du fournisseur d'identité, la cause dans
  le journal standard (`access_denied`, `sign_in_refused`), sans identité. **Exception, reproduite le 2026-12-22** (compte Keycloak
  temporaire, courriel fictif non vérifié, supprimé ensuite) : connexion refusée, et le journal standard écrit **le courriel en clair**,
  une ligne (« Error redeeming code during OAuth2 callback: email not verified: email in id_token (<courriel>) isn't verified ») ; pas
  de ligne `[AuthFailure]` dans ce cas. Un compte sans courriel donne la même ligne, avec des parenthèses vides ;
- **jeton refusé** (extension) : signature invalide, jeton expiré ou absent : la cause seule. Audience refusée ou courriel non vérifié :
  le message du journal standard reprend les réclamations du jeton, **courriel, `sub` et groupes** (EXT-70, risque accepté).

Un identifiant n'apparaît donc plus que dans le **journal standard** d'oauth2-proxy, pour ces refus ; jamais dans les lignes
d'authentification et de requête, ni dans le journal d'accès de Traefik. Le couper ferait perdre les erreurs de démarrage et de
découverte. La traçabilité nominative des connexions réussies est chez le fournisseur d'identité.

## 4. RSSI

| À décider ou à vérifier | Pourquoi | Bloquant |
|---|---|---|
| **Pentest externe** (6) : [`perimetre-pentest.md`](./perimetre-pentest.md) | Exigé avant toute donnée réelle | **Oui** |
| Valider les risques acceptés (🟡, section 7) et ceux sans correctif | État daté dans `DEPENDENCIES.md` | **Oui** |
| Secrets neufs (16) | Ceux du laboratoire ont été exposés dans des sessions de travail | **Oui** |
| Traçabilité des connexions chez le fournisseur d'identité (25) | oauth2-proxy n'écrit aucun identifiant pour une connexion réussie ; seul son journal standard en garde pour certains refus (§3, EXT-70) | Non |
| Supervision : destination des alertes, antivirus ICAP (10) | Désactivés par défaut | Non |

## 5. Juridique, référents et mainteneur

- **Juridique** : conditions d'usage des services d'IA autorisés, dont l'utilisation des données pour l'entraînement des modèles et le
  lieu d'hébergement. La licence est réglée : AGPL-3.0 (14, EXT-05).
- **Référents** : liste des sites d'IA autorisés et mode retenu (guidé, averti, forcé) ; essai des marqueurs `⟦TYPE_N⟧` sur chacun (EXT-E-05,
  vérifié avec ChatGPT seulement) ; recueil des manques de détection par **cas reconstitués**, jamais réels (D-084).
- **Mainteneur** : `ENABLE_DOCUMENTS_API` activée ou non (30) ; images construites depuis une branche poussée, condensats notés (12) ;
  GitHub Actions toujours désactivé (15) ; ouverture dans **Word** des DOCX de `~/obfusk8-test-manuel/docx`.

## 6. Formation des agents : limites connues

**La relecture attentive est obligatoire** : obfusk8 aide, il ne garantit pas. **Aucun chiffre de détection n'est une garantie** : ceux
du projet (corpus principal, secrets, flux documents) sont mesurés sur un **corpus synthétique qui a servi à régler les règles** ; sur
de vrais documents, le taux est inconnu et sans doute plus bas. Cas connus où une valeur peut échapper :
- un prénom seul, sans indice (« xavier est absent ») ;
- des noms en liste serrée (tableau de garde) ; un nom de consonance étrangère, un texte en anglais ;
- une clé ou un jeton longs sur une **page numérisée** ou une photo (l'OCR lit mal une suite aléatoire de caractères), ou un long
  jeton coupé par un retour à la ligne dans un PDF ;
- une écriture manuscrite, un visage, une signature.

À dire aussi :
- les marqueurs `⟦TYPE_N⟧` sont à **laisser intacts** dans la réponse de l'IA : un marqueur modifié n'est pas restauré ;
- « Nouveau prompt » efface la correspondance mais **garde la connexion** ; « Tout effacer et se déconnecter » **met fin à la session**
  de l'extension (« … partout » ferme aussi la session web d'obfusk8 et celle du fournisseur d'identité) ;
- **documents longs** (D-093) : un PDF de 120 pages et 50 Mo au plus, environ 120 pages de texte dense ou 50 pages numérisées ; au-delà,
  ou si l'analyse dépasse 5 minutes, il est **refusé** avec un message qui propose de le **découper** (jamais de résultat partiel). La
  page d'attente et l'onglet Documents affichent la page en cours (« page 34 sur 80 ») ou l'attente d'un autre document ; l'analyse
  s'annule à tout moment. Une révision non générée est perdue au bout d'une heure : générer avant ;
- une page de PDF floue (photo ou scan) est **refusée** : reprendre la photo nette, à plat, éclairée, ou utiliser un scanner. Une image
  (JPEG, PNG) sans texte lisible, floue comprise, demande une **confirmation** de l'agent avant d'être générée (D-073) ;
- « Tout effacer et se déconnecter » en fin de tâche ;
- un graphique ou un SmartArt est retiré du document, sauf si l'agent décide de le garder ; un formulaire PDF devient du texte simple ;
- une valeur manquée : dans un PDF ou une image, tracer un rectangle ; dans un DOCX ou un CSV, la **sélectionner** puis « Masquer
  partout » (D-092) : toutes ses occurrences sont masquées, majuscules et accents compris, en mots entiers ; vérifier le nombre
  affiché ; les images d'un DOCX ne sont pas couvertes (les cocher à part). Au-delà de 2 000 occurrences, seules les premières sont
  surlignées une à une, toutes sont masquées. Refus possibles : sélection de moins de deux lettres ou chiffres, ou de plus de 200
  caractères (sélectionner un passage plus court, par exemple le nom seul) ; plus de 50 textes ajoutés au même document (annuler les
  textes inutiles) ; texte introuvable (vérifier la sélection). Le terme refusé n'est **jamais** masqué : ne pas générer tant qu'il
  reste visible ;
- ce que le journal des événements enregistre.

## 7. Risques acceptés à relire

| Constat | Risque | Justification |
|---|---|---|
| EXT-36, EXT-53 | Mots de passe de test exposés | Laboratoire seulement ; secrets neufs au pilote |
| EXT-59 | Plusieurs comptes peuvent saturer la file de documents | Quota par agent, plafond commun |
| EXT-66 | Jeton destiné à oauth2-proxy accepté par l'API | Même utilisateur, mêmes droits ; inscription unique chez Entra ID |
| EXT-70 | Identité d'un jeton refusé dans le journal d'oauth2-proxy | Accès restreint, conservation courte |
| EXT-85 | Contenu caché non traité : masque de transparence (PDF) ; métadonnées des images EMF (texte invisible, TIFF et JPEG 2000 traités le 2026-12-22, D-091) | Accepté le 2026-12-22 ; cité dans le périmètre du pentest |
| EXT-E-01 | Texte restauré dans l'historique du presse-papiers | Copie volontaire, avertissement, stratégie de poste |
| EXT-E-19 | Verrouillage non signalé par Firefox | Délai d'inactivité, avis affiché |
| EXT-E-20 | Document caviardé bloqué sur Gemini et Copilot sous Firefox | Échec dans le sens sûr |
| EXT-E-24 | Accès à un site retiré par l'agent | Signalé et journalisé |

## 8. Maintien en condition de sécurité

**Mise en production.** Avant l'ouverture : secrets neufs ; aucun compte de test ; Entra ID à la place de Keycloak ; certificats de
l'établissement ; aucun composant de laboratoire ; seuls les ports 80 et 443 ouverts, sur `BIND_ADDRESS`. Contrôles, commande par commande :
[`deploiement-pilote.md`](./deploiement-pilote.md) §6.

**Veille.** Mensuelle, première semaine du mois. **Immédiate** pour un avis HIGH ou CRITICAL sur un composant exposé (Traefik,
oauth2-proxy, `app`, fournisseur d'identité) : analyse sous 24 h ouvrées, correctif sous 72 h si l'établissement est exposé.
trivy et OSV ne suffisent pas : lire aussi les avis des projets (EXT-86).

**Procédure de mise à jour** (détail : [`maintenance-dependances.md`](./maintenance-dependances.md)) :
1. vérifier l'avis, la version corrigée et le condensat **à la source** ;
2. étiqueter les images en service et sauvegarder (journal d'audit, `.env`, secrets) ;
3. modifier les versions, reconstruire, analyser avec trivy ;
4. **sur une machine de test**, rejouer les suites et les bancs : corpus ≥ 0,953, secrets 21/21, zones des documents, jetons (seuils de
   non-régression sur le corpus synthétique, pas une garantie de détection) ;
5. mettre en production, contrôler la connexion et un document fictif ;
6. au moindre écart, revenir aux images étiquetées (surcharge `docker-compose.rollback-*.yml`) ;
7. consigner dans `DEPENDENCIES.md`.

**Qui fait quoi** (proposition, à valider) :

| Tâche | DSI | RSSI | Mainteneur |
|---|---|---|---|
| Veille mensuelle et avis urgents | Informée | Reçoit la liste, arbitre les risques | **Fait** |
| Préparation et essai d'une mise à jour | Fournit la machine de test | — | **Fait** |
| Mise en production, sauvegarde, retour arrière | **Fait** | Informé | Assiste |
| Système de l'hôte, Docker, certificats, pare-feu | **Fait** | Contrôle | — |
| Acceptation d'une vulnérabilité restante | Consultée | **Décide** | Propose, justifie |
| Incident de sécurité | Isole | **Pilote** | Analyse, corrige |

**À trancher** : la DSI doit disposer d'une machine de test distincte, et d'un remplaçant du mainteneur (une seule personne aujourd'hui).

**État des vulnérabilités à la livraison.** Dernier contrôle : **2026-12-22** (trivy 0.77.0, base du 2026-12-21, toutes les images en
service). Tableau et justifications : [`DEPENDENCIES.md`](./DEPENDENCIES.md), « État des vulnérabilités au
2026-12-22 ». **À refaire le jour de la livraison.** Aucune vulnérabilité HIGH ou CRITICAL corrigeable selon trivy dans les images
livrées ; Traefik et oauth2-proxy : sans version publiée qui corrige (EXT-72, EXT-73).

## 9. Constats encore ouverts (⏳), classés

Revue du 2026-12-21 de tous les constats ouverts des deux dépôts. Les autres sont cités plus haut (EXT-72, EXT-73, EXT-E-02, EXT-E-05,
EXT-E-17, EXT-E-27 ; EXT-85 accepté, §7 ; EXT-05 réglé, §5). **Classement validé le 2026-12-22.**

| Classe | Constats | Ce qu'il faut faire |
|---|---|---|
| Limites de détection : révision humaine, formation (§6) | EXT-18 (filtre des noms propres), EXT-19 (analyse en français seulement), EXT-32 (noms dans une liste dense). EXT-40, EXT-41 et EXT-42 levés le 2026-12-22 (D-091) | Citées dans la formation ; traitées avec la détection, après le pilote (D-083) |
| À décider avant le pilote | EXT-68 (identité sous Entra ID) | Choisir l'inscription d'application si l'établissement utilise Entra ID |
| À vérifier au test manuel | EXT-E-14 (verrouillage de session sous Windows et Edge) | Sur un poste du pilote |
| Exploitation | EXT-01 (images construites localement, non publiées), EXT-06 (nom du projet Compose et chemins fixes), EXT-25 (hôte sans swap) | Repris dans le guide de déploiement : nom `obfusk8`, chemins, dimensionnement de l'hôte |
| Laboratoire ou tests seulement | EXT-63, EXT-65, EXT-69, EXT-E-03, EXT-E-13, EXT-E-25, EXT-E-26 | Aucune action pour le pilote |

## 10. Points de D-045 réglés ou repris ailleurs

Pour que chaque numéro de D-045 ait sa place ici. État au 2026-12-22.

| Point | Objet | État |
|---|---|---|
| 1 | Phase 2 ter validée et fusionnée | Fait le 2026-10-07 (`5873e0e`) |
| 2 | EXT-51 et EXT-47 (quota, identité obligatoire des documents) | Traités par la phase « disponibilité » (D-048, D-050) ; risque résiduel EXT-59, §7 |
| 3 | Exposition de Keycloak (EXT-54, EXT-55) | Sans objet pour le pilote : Keycloak réservé au laboratoire (D-046) |
| 8 | Avertissement aux utilisateurs pilotes : révision obligatoire, faux négatifs connus | Repris au §6 (formation des agents) |
| 13 | API texte désactivée sauf si le pilote inclut l'extension | Le pilote inclut l'extension (§1) : API texte activée |
| 18 | Option 2 de D-010 : jeton OIDC propre à l'extension | Fait et prouvé au laboratoire (D-057) ; reste la configuration chez le fournisseur de l'établissement (§2, points 4 et 24) |
| 19 | Effacement automatique au verrouillage et après inactivité | Fait (extension D-014, D-058) ; vérification sous Windows et Edge : point 27, §2 |
| 21 | Émetteur OIDC en HTTPS obligatoire | Fait : toute construction de l'extension exige un émetteur `https:` (extension D-019) |
| 28 | Images insérées des pages texte d'un PDF lues | Fait au lot 3 de la passe finale (D-080, validée le 2026-12-21) |
| 29 | Limite de temps réellement appliquée au traitement d'un document | Fait au lot 2 de la passe finale (D-079, validée le 2026-12-21) |
