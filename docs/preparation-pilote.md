# Dossier de préparation du pilote

État au 2026-12-21, fin de la passe finale du prototype. Ce dossier reprend D-045 (`docs/DECISIONS.md`) **par interlocuteur** : ce qu'il faut
décider ou vérifier, et pourquoi. Le numéro entre parenthèses est celui de D-045. Installation : [`deploiement-pilote.md`](./deploiement-pilote.md).

**Règle** : aucune donnée réelle avant le pentest et la levée des points marqués **Bloquant**.

## 1. Ce que le pilote met en service

Un serveur obfusk8 (documents et API texte), sans accès à Internet, derrière le fournisseur d'identité de l'établissement ; une extension
pour Edge et Chrome, éventuellement Firefox ESR. Keycloak et les comptes de test restent au laboratoire (D-046).

## 2. DSI

| À décider ou à vérifier | Pourquoi | Bloquant |
|---|---|---|
| Inscrire l'application dans Entra ID, **une seule inscription** pour le serveur et l'extension (4, 24) | Chez Entra ID, l'identifiant d'un agent change d'une application à l'autre : deux inscriptions donneraient deux pseudonymes par agent, donc deux quotas et deux traces | **Oui** |
| Jetons en version 2 ; courriel vérifié ; groupe autorisé en GUID (5) | Le serveur vérifie quel client a obtenu le jeton (`EXTENSION_ALLOWED_AZP`) ; un compte sans courriel est refusé | **Oui** |
| Accès sortant réservé à oauth2-proxy, vers le seul fournisseur d'identité (4) | Le reste de la pile n'a aucun accès à Internet ; ce réseau n'est pas encore conçu | **Oui** |
| Certificat de l'établissement (7) | Celui du laboratoire n'est reconnu que par la VM de test | **Oui** |
| Machine : 4 vCPU et 8 Go au minimum ; nombre d'agents (11, 17) | Les documents en attente de révision sont gardés en mémoire ; `MAX_PENDING_JOBS` en dépend | **Oui** |
| **Test manuel sous Edge** (jamais fait) : parcours complet, mode forcé | Edge est la cible principale, avec Chrome ; seul Chromium a été testé à la main | **Oui** |
| Verrouillage du poste (`Win + L`) signalé à l'extension sous Windows (27) | Il efface le travail et la connexion ; sous Linux et Firefox, seul le délai d'inactivité agit | **Oui** |
| Distribution de l'extension : identifiant attribué par la boutique, liste `EXTENSION_ALLOWED_ORIGINS` | Le serveur n'accepte que des extensions listées exactement | **Oui** |
| Renouvellement silencieux du jeton pendant une journée (26) | Non vérifié avec Entra ID | Non |
| L'installation forcée empêche-t-elle l'agent de retirer l'accès à un site ? (35) | Sinon le contrôle s'arrête sur ce site ; l'extension le signale et le journalise | Non |
| Presse-papiers : historique et synchronisation désactivés (20) | Un texte restauré puis copié y resterait | Non |
| Postes partagés : délai d'inactivité raccourci, verrouillage automatique (22, 32), `prompt=login` (23) | Le délai par défaut est de 60 min | Selon le parc |
| Firefox (33, 34) : test manuel sous ESR, signature, Gemini et Copilot en mode forcé | Cible secondaire, validée par tests automatiques seulement ; un document caviardé est bloqué sur Gemini et Copilot | Si le pilote l'inclut |
| Sauvegardes : journal d'audit, configuration, secrets (9) | Aucune sauvegarde automatique n'est fournie | Non |

## 3. DPO

| À décider ou à vérifier | Pourquoi | Bloquant |
|---|---|---|
| Analyse d'impact et base légale du pilote | Données de santé ; hors de la portée du projet | **Oui** |
| Journal des événements de sécurité : durée (30 jours par défaut), accès, information (36) | Il rattache des contournements à un agent. Note proposée : [`note-agents-evenements.md`](./note-agents-evenements.md) | **Oui** |
| Conservation des journaux et de l'audit (25) | Les journaux d'oauth2-proxy peuvent contenir le courriel d'un jeton refusé (EXT-70) | **Oui** |
| Audit des documents : consultation réservée au groupe d'administrateurs `AUDIT_ADMIN_GROUPS` (D-086), fermée si aucun groupe n'est désigné | Désigner ce groupe (qui consulte l'audit, et pourquoi) | **Oui** |
| Limites de détection à dire aux agents (8, section 6) | Une valeur non détectée part si l'agent ne la voit pas | **Oui** |
| Visages, signatures, tampons : non détectés (31) | Une image sans texte n'est générée qu'après confirmation de l'agent | À discuter |

## 4. RSSI

| À décider ou à vérifier | Pourquoi | Bloquant |
|---|---|---|
| **Pentest externe** (6) : [`perimetre-pentest.md`](./perimetre-pentest.md) | Exigé avant toute donnée réelle | **Oui** |
| Valider les risques acceptés (🟡, section 7) et ceux sans correctif | État daté dans `DEPENDENCIES.md` | **Oui** |
| Secrets neufs (16) | Ceux du laboratoire ont été exposés dans des sessions de travail | **Oui** |
| Traçabilité des connexions chez le fournisseur d'identité (25) | Les journaux d'oauth2-proxy ne gardent plus d'identifiant direct | Non |
| Supervision : destination des alertes, antivirus ICAP (10) | Désactivés par défaut | Non |

## 5. Juridique, référents et mainteneur

- **Juridique** : licence à clarifier avant toute distribution (14, EXT-05 : en-têtes AGPL-3.0, fichier `LICENSE` en GPL-3.0) ; conditions
  d'usage des services d'IA autorisés.
- **Référents** : liste des sites d'IA autorisés et mode retenu (guidé, averti, forcé) ; essai des marqueurs `⟦TYPE_N⟧` sur chacun (EXT-E-05,
  vérifié avec ChatGPT seulement) ; recueil des manques de détection par **cas reconstitués**, jamais réels (D-084).
- **Mainteneur** : `ENABLE_DOCUMENTS_API` activée ou non (30) ; images construites depuis une branche poussée, condensats notés (12) ;
  GitHub Actions toujours désactivé (15) ; ouverture dans **Word** des DOCX de `~/obfusk8-test-manuel/docx`.

## 6. Formation des agents : limites connues

**La relecture attentive est obligatoire** : obfusk8 aide, il ne garantit pas. Cas connus où une valeur peut échapper :
- un prénom seul, sans indice (« xavier est absent »), ou un nom en minuscules dans un **document** ;
- des noms en liste serrée (tableau de garde) ; un nom de consonance étrangère, un texte en anglais ;
- un numéro coupé par un retour à la ligne dans un PDF ;
- un mot de passe ou une clé dans un document (détectés dans un prompt, pas dans un document) ;
- un CSV où une seule colonne porte un titre reconnu ;
- une écriture manuscrite, un visage, une signature.

À dire aussi : « Tout effacer » en fin de tâche ; un graphique ou un SmartArt est retiré du document, sauf si l'agent décide de le garder ;
un formulaire PDF devient du texte simple ; ce que le journal des événements enregistre.

## 7. Risques acceptés à relire

| Constat | Risque | Justification |
|---|---|---|
| EXT-36, EXT-53 | Mots de passe de test exposés | Laboratoire seulement ; secrets neufs au pilote |
| EXT-59 | Plusieurs comptes peuvent saturer la file de documents | Quota par agent, plafond commun |
| EXT-66 | Jeton destiné à oauth2-proxy accepté par l'API | Même utilisateur, mêmes droits ; inscription unique chez Entra ID |
| EXT-70 | Identité d'un jeton refusé dans le journal d'oauth2-proxy | Accès restreint, conservation courte |
| EXT-85 | Contenu caché non traité : texte de la couleur du fond et masque de transparence (PDF) ; métadonnées des images JPEG 2000, TIFF et EMF | Accepté le 2026-12-22 ; cité dans le périmètre du pentest |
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
4. **sur une machine de test**, rejouer les suites et les bancs : corpus ≥ 0,953, secrets 21/21, zones des documents, jetons ;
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

Revue du 2026-12-21 de tous les constats ouverts des deux dépôts. Les autres sont cités plus haut (EXT-05, EXT-72, EXT-73, EXT-85,
EXT-E-02, EXT-E-05, EXT-E-17, EXT-E-27). Classement proposé, à valider.

| Classe | Constats | Ce qu'il faut faire |
|---|---|---|
| Limites de détection : révision humaine, formation (§6) | EXT-18 (filtre des noms propres), EXT-19 (analyse en français seulement), EXT-32 (noms dans une liste dense), EXT-40 (CSV à une colonne), EXT-41 (téléphone coupé en fin de ligne d'un PDF), EXT-42 (secrets non cherchés dans les documents) | Citées dans la formation ; traitées avec la détection, après le pilote (D-083) |
| À décider avant le pilote | EXT-68 (identité sous Entra ID) | Choisir l'inscription d'application si l'établissement utilise Entra ID |
| À vérifier au test manuel | EXT-E-14 (verrouillage de session sous Windows et Edge) | Sur un poste du pilote |
| Exploitation | EXT-01 (images construites localement, non publiées), EXT-06 (nom du projet Compose et chemins fixes), EXT-25 (hôte sans swap) | Repris dans le guide de déploiement : nom `obfusk8`, chemins, dimensionnement de l'hôte |
| Laboratoire ou tests seulement | EXT-63, EXT-65, EXT-69, EXT-E-03, EXT-E-13, EXT-E-25, EXT-E-26 | Aucune action pour le pilote |
