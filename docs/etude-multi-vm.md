# Étude : répartir le traitement sur plusieurs VM (D-095)

Étude seule, **aucun code écrit**. Le pilote se fait sur **une VM** bien dimensionnée ; le multi-VM reste à l'état d'étude (décisions
humaines du 2026-12-24). L'étape B, la mise en œuvre, demande une nouvelle validation. Les mesures sur une VM sont dans le
[compte rendu du test de charge](./archives/comptes-rendus/charge-50-agents-report.md) (D-096), le dimensionnement dans le
[guide de déploiement](./deploiement-pilote.md#1-machine).

Architecture : **une VM d'entrée** (Traefik, oauth2-proxy), **N VM de traitement** (`app`, analyseur, Traefik local), **N = 1 par
défaut**, avec le comportement actuel. L'identifiant du document porte celui de sa VM (pas de cookie d'affinité).

**Vérifié à la source** (code de Traefik v3.7.23 et bibliothèque standard de Go, 2026-12-24) : ce qui est marqué « vérifié (source) ».
Rien n'a été essayé sur deux VM.

## 1. Ce qui lie `app` à une instance

| État (fichier) | Aujourd'hui | Avec N instances |
|---|---|---|
| Documents en attente `PENDING_JOBS`, analyses `ANALYSES`, réservations (`main.py`) | Mémoire du processus | Locaux à la VM du document : c'est voulu (ni Redis ni stockage partagé). Toute route d'un document doit arriver sur sa VM (§2). |
| Fichiers finaux (`WORKDIR`), propriétaires des résultats `_RESULT_OWNERS`, résultats de l'API (`documents_api._Results`) | Disque et mémoire locaux | Locaux, même aiguillage (téléchargement, aperçus du résultat). Perdus avec la VM (accepté). |
| Quotas `MAX_PENDING_JOBS_PER_USER`, `MAX_PENDING_JOBS`, `MAX_PENDING_MB` | Par processus | Par VM (§4). |
| File d'analyse et équité (`_ANALYSING_USERS`, `_WAITING_ANALYSES`, `_LAST_TURNS`), fils de génération | Par processus | Par VM : un agent peut avoir une analyse sur chaque VM (§4). |
| API texte (`text_api.py`, `AnalysisGate`) | Sans état, garde de concurrence par processus | Répartissable à la requête vers n'importe quelle VM ; garde par VM. |
| Journal d'audit (`/var/log/anonymiseur-audit`), journal des événements, `/api/audit` | Fichiers locaux, lus par `/api/audit` | Un journal par VM, de référence, avec le nom de la VM sur chaque ligne ; collecte par l'outil de l'établissement ; `/api/audit` VM par VM (§7). |
| État des alertes `_ALERT_STATE`, `/metrics` | Par processus | Par VM : chaque VM alerte pour elle-même (le SIEM reçoit déjà le syslog) ; métriques à collecter par VM. |
| Session web (cookie oauth2-proxy), limites de débit Traefik | Entrée | Inchangés : une seule entrée. |
| Secret de passerelle | Un par pile | **Un par VM**, connu de cette VM seulement (§5). |

## 2. Aiguillage d'un document vers sa VM

- **Identifiant de document = préfixe de VM + aléa** : garder 32 caractères hexadécimaux (format vérifié par `main.py`,
  `documents_api.py` et l'extension, `JOB_ID`), dont 4 tirés au hasard une fois par VM (préfixe de routage) et 28 aléatoires
  (112 bits, au lieu de 128). **Aucune modification de l'extension.**
- **Traefik route d'après le chemin** : un routeur par VM et par famille de routes, règle `PathRegexp` sur le préfixe
  (`/api/v1/documents/<préfixe>[0-9a-f]{28}`, `/api/analysis/…`, `/api/preview_image/…`, `/api/cancel/…`, `/api/terms/…`,
  `/api/download/…`), avec les mêmes intergiciels qu'aujourd'hui (débit, plafond de corps, `oidc-auth`, secret de passerelle).
- **Route où l'identifiant est dans le corps** : la génération web `POST /api/finalize` (`job_id` en champ de formulaire). Proposition :
  `POST /api/finalize/{job_id}` (le JavaScript de la page de révision est servi par `app` elle-même, donc changé avec elle ; l'ancienne
  route gardée quand N = 1). L'API de l'extension a déjà l'identifiant dans le chemin.
- **Rien n'est révélé, aucun contournement** : le préfixe ne dit que « même VM » ; il n'autorise rien, le contrôle de propriétaire
  reste sur la VM (`sub`). **Préfixe inconnu** : un routeur « attrape-tout » des familles ci-dessus envoie la requête au service
  `toutes` ; une VM quelconque répond, par le même code, le **même 404** que pour un document inconnu (même corps, mêmes en-têtes).
  Test prévu : préfixe inconnu, préfixe connu avec un aléa inconnu et document d'un autre agent, trois réponses identiques.
- **Le préfixe survit au redémarrage** : tiré une fois à l'installation de la VM, écrit dans sa configuration (`VM_ROUTING_PREFIX` du
  `.env`), jamais retiré au sort au démarrage. Sinon les identifiants des fichiers finaux encore sur disque (`FILE_TTL_SECONDS`)
  n'arriveraient plus à leur VM. Réglage mal formé : `app` refuse de démarrer. Vide (N = 1) : identifiants actuels, inchangés.
- **Collision refusée** : le script qui génère la configuration de l'entrée (§6) s'arrête si deux VM ont le même préfixe (ou le même
  nom, ou la même adresse), et ne remplace pas la configuration en service. Second contrôle, avant de recharger la
  configuration : le même script lit le préfixe que chaque VM annonce sur son port `sante` et s'arrête s'il diffère de la liste.
- Écarté : affinité par cookie (l'extension n'en a pas), par adresse IP (NAT, Citrix, Wi-Fi), table de correspondance partagée
  (état partagé refusé).

## 3. Dépôt, santé et vidange (réponse du 2026-12-24 : deux services Traefik)

**Trois familles de services sur l'entrée** (fournisseur fichier, §6), toutes en TLS mutuel vers les VM (§5) :

| Service | Serveurs | Contrôle de santé | Reçoit |
|---|---|---|---|
| `depot` | les N VM, tourniquet | `GET /health/depot` : en échec si la VM est **pleine** ou **en vidange** | `POST /api/detect` (web), `POST /api/v1/documents` (extension) |
| `vm-<nom>` (un par VM) | une seule VM | `GET /health` : en échec seulement si la VM est arrêtée | toutes les routes d'un document existant (aiguillage par préfixe, §2), génération comprise |
| `toutes` | les N VM, tourniquet | `GET /health` | pages sans document (`/`, ressources statiques), API texte, événements de l'extension |

Ce dernier service est un ajout de l'étude : sans lui, une VM pleine ne servirait plus la page d'accueil ni l'API texte, qui ne
coûtent presque rien en mémoire.

- **« Pleine »** : `/health/depot` échoue quand un document de taille maximale ne passerait plus le contrôle d'entrée, soit
  `MAX_PENDING_JOBS` atteint, ou mémoire en attente + `ANALYSIS_RESERVED_FILES` × `MAX_UPLOAD_MB` > `MAX_PENDING_MB`. Un écart réglable
  évite les bascules répétées. Avec 1 000 Mo (D-096) et des dépôts de 50 Mo, une VM est « pleine » à 900 Mo occupés, soit 10 % de
  place gardée.
  **Décidé** : garder la place d'un dépôt de taille maximale ; à revoir seulement si des mesures montrent trop de place perdue.
- **« En vidange »** : un indicateur posé par l'exploitant, par exemple un fichier lu par `app` ou un signal ; le mécanisme est à
  choisir à l'étape B, sans appel système nouveau. La VM sort du service `depot`, mais garde `vm-<nom>` et `toutes` jusqu'à la fin des
  révisions (§8).
- **Délai entre deux contrôles** (`interval`, `timeout` et `unhealthyInterval`, ce dernier égal à `interval` par défaut : vérifié (source)).
  **Validé : 5 s**, avec un délai de réponse de 2 s. Une VM qui devient pleine reçoit donc encore des dépôts
  pendant 5 s au plus.
  - Ces dépôts sont refusés à l'entrée par `app` (contrôle actuel, rien d'admis n'est jamais retiré).
  - **Changement nécessaire** : le 503 global d'`app` doit porter `Retry-After: 6`, plus long que l'intervalle. Aujourd'hui seul le 429
    par agent en porte un.
  - L'extension réessaie déjà une fois après un `Retry-After` de 10 s au plus (`client.ts`, `RETRY_ONCE`). Au bout de 6 s, la VM pleine
    est sortie du tourniquet : le second essai arrive ailleurs.
  - Prix : 50 Mo envoyés deux fois, seulement dans cette fenêtre de 5 s. La route de capacité préalable n'est plus nécessaire.
- **Toutes les VM pleines** : `depot` n'a plus de serveur, et Traefik répond lui-même 503 « no available server » en texte brut.
  - Le formulaire web l'afficherait tel quel ; l'extension montrerait un message générique (pas de `detail` JSON).
  - Proposition : l'intergiciel `errors` de Traefik (déjà utilisé pour la connexion, `oauth2-errors`), sur 503, va chercher une page
    servie par le service `toutes`. Les VM pleines restent vivantes et répondent : `/erreur/plein` en HTML pour le web, en JSON
    `{"detail": …}` avec `Retry-After` pour l'API. Le texte est celui de `too_many_pending_megabytes` (« Réessayez dans quelques
    minutes… »), en FR/EN.
  - Effet de bord : cet intercepteur remplace aussi les 503 propres à `app` sur ces deux routes (plafond en documents ou en
    mégaoctets) par ce même message générique. C'est acceptable, puisque le conseil est identique.
  - `Content-Type` et `Retry-After` de la page d'erreur arrivent bien à l'agent, avec le code 503 d'origine : vérifié (source).
  - Sans réglage, Traefik recopie **tous** les en-têtes de la requête, jeton et cookie compris, vers le service d'erreur : poser
    `errorRequestHeaders` vide, comme `auth-errors` aujourd'hui (vérifié (source)).
  - Si toutes les VM sont **arrêtées**, et pas seulement pleines, l'erreur brute reste : c'est une panne totale, hors objectif.
    Une page servie par l'entrée demanderait un composant de plus : écarté.
- **Ces routes ne sont jamais exposées aux agents** : les contrôles de santé de Traefik vont directement à l'adresse du serveur,
  sans passer par un routeur. Le Traefik local de chaque VM (§5) a deux points d'entrée :
  - `requetes` (:8443, TLS mutuel) : toutes les routes de l'application **sauf** `PathPrefix(/health)` et `/erreur/`. Un agent qui
    demande `/health` ou `/health/depot` à l'entrée obtient le 404 du Traefik local.
  - `sante` (:8444, TLS mutuel) : `/health`, `/health/depot` et `/erreur/plein` seulement. Côté entrée, le contrôle de santé vise ce
    port (option `port`), comme l'intergiciel `errors`. Le pare-feu n'ouvre :8444 qu'à l'adresse de l'entrée.
  - `/health/depot` exige en plus le secret de passerelle, injecté par le Traefik local (§5) ; `/health` reste exempté comme aujourd'hui.
  - Tests de l'étape B : `/health`, `/health/depot` et `/erreur/plein` demandés par un agent répondent 404, sur le web et avec le jeton
    de l'extension.
- **N = 1** : rien de tout cela. La pile actuelle, son fournisseur Docker et son comportement sont inchangés.

## 4. Quotas et équité (réponse : par VM)

Les quotas sont **par VM**, sans état partagé. Le maximum réel par agent avec N VM de traitement :

| Limite | Où | Maximum par agent |
|---|---|---|
| Documents en attente (`MAX_PENDING_JOBS_PER_USER`, 3) | chaque VM | **3 garantis, jusqu'à 3 × N** : au-delà de 3, un dépôt qui tombe sur une VM où l'agent en a déjà 3 reçoit le 429 actuel, dont le `Retry-After` vaut souvent plus de 10 s. L'extension ne réessaie donc pas et prévient l'agent. |
| Analyses simultanées (une par agent, équité D-094) | chaque VM | **N** (une par VM où l'agent a un document en analyse) |
| Mémoire occupée | chaque VM | 3 × N × 50 Mo de fichiers au plus, en restant sous `MAX_PENDING_MB` de chaque VM |
| Débit des dépôts (Traefik : 5/min et 10 d’avance, par adresse et par agent) | entrée | **inchangé** : compté une seule fois, sur l'entrée |
| API texte (débit par agent) | entrée | inchangé ; la garde de concurrence `AnalysisGate` est par VM |

- Ce que l'agent y gagne : la charge d'une VM ne le bloque jamais sur une autre.
- Ce qu'il y perd : un quota moins prévisible au-delà de 3 documents.
- Le débit des dépôts reste la vraie borne : 10 documents d'avance, puis 5 par minute, quel que soit N.
- Le dimensionnement doit retenir le pire cas : un même agent peut occuper 3 places sur chaque VM.

## 5. Liaison entre VM (réponse : TLS mutuel terminé par un Traefik local)

- **Deux autorités internes**, distinctes de celle du laboratoire et utilisées pour cette seule liaison :
  - autorité « serveurs » : signe le certificat de chaque VM de traitement, usage `serverAuth` seulement, nom de la VM ;
  - autorité « entrée » : signe **un seul** certificat, celui de l'entrée, usage `clientAuth` seulement.
  - Le Traefik local n'accepte que l'autorité « entrée ». Le certificat d'une VM de traitement ne permet donc **pas** de se connecter à
    une autre, pour deux raisons indépendantes : mauvaise autorité, mauvais usage.
  - Pourquoi pas une seule autorité avec des usages séparés : Go refuse un certificat client limité à `serverAuth`, mais **accepte un
    certificat qui ne déclare aucun usage** (vérifié (source)). Une seule erreur d'émission ouvrirait toutes les VM. Traefik ne sait pas
    non plus filtrer sur le nom du certificat client.
  - Côté entrée, un `serversTransport` par VM, avec `serverName` = nom de la VM et `rootCAs` = autorité « serveurs » : une VM ne peut
    pas se faire passer pour une autre.
  - Les clés des autorités ne sont sur aucune VM. **Test prévu** : une VM de traitement tente de joindre une autre avec son propre
    certificat, puis sans certificat, puis avec un certificat sans usage déclaré ; les trois sont refusées à la poignée de main.
- **Traefik local** sur chaque VM (même image épinglée par condensat, déjà auditée), **configuré par fichier seulement** : une seule
  application à servir, à une adresse connue.
  - Pas d'accès à l'API Docker sur les VM de traitement, donc **pas de docker-socket-proxy** : un composant et une surface en moins.
  - `clientAuthType: RequireAndVerifyClientCert`, autorité « entrée » seule. Un certificat absent, expiré ou d'une autre autorité est
    refusé à la poignée de main. `app` ne touche pas au TLS : profil seccomp et surface inchangés.
- **Pas de double comptage des limites de débit** : aucun intergiciel `ratelimit` sur le Traefik local.
  - Toutes les limites restent sur l'entrée, une seule fois, avec les mêmes critères (`X-Auth-Request-User` ou adresse du client).
  - Une limite sur le Traefik local serait de toute façon fausse : il ne voit qu'une adresse, celle de l'entrée, qui regrouperait
    tous les agents.
  - Le plafond de corps (`buffering`) peut être répété localement par défense, car il ne compte rien.
- **En-têtes d'identité et adresse du client : acceptés seulement depuis l'entrée.**
  - Le port `requetes` n'est joignable que par le porteur du certificat de l'entrée : aucun autre client ne peut présenter
    `X-Auth-Request-*`.
  - `forwardedHeaders.trustedIPs` = adresse de l'entrée, seule crue pour `X-Forwarded-For` ; `aliasHeadersStrategy=delete`, comme
    aujourd'hui (EXT-71).
  - L'entrée continue d'effacer toute copie envoyée par l'agent (`authResponseHeaders` d'`oidc-auth`, D-086).
  - Tests prévus : en-têtes forgés par un agent, et envoyés directement à une VM.
- **Un secret de passerelle par VM** (décidé), pour qu'une VM compromise n'ouvre pas les autres :
  - chaque VM génère le sien (`generate-secrets.sh`) ; **son Traefik local l'injecte** après avoir vérifié le certificat de l'entrée,
    et `app` le compare en temps constant, comme aujourd'hui ;
  - il ne quitte jamais sa VM et l'entrée ne le connaît pas. Il garde son rôle : empêcher un conteneur voisin de joindre `app` sans
    passer par Traefik ; la preuve « vient de l'entrée » est portée par le TLS mutuel ;
  - écarté : injecté par l'entrée. Les services `depot` et `toutes` répartissent entre les VM : il faudrait un intergiciel par service
    (possible en 3.7, vérifié (source)), et l'entrée garderait tous les secrets.
- **Pare-feu** :
  - VM de traitement : :8443 et :8444 depuis l'adresse de l'entrée, :8445 (`mesures`) depuis le collecteur sur le réseau
    d'administration, rien entre VM de traitement, et rien en sortie, comme aujourd'hui.
  - L'analyseur reste sur le réseau Docker interne de chaque VM.
  - Entrée : sortie vers les VM sur ces deux ports seulement.
- **Certificats** : durée de vie courte et procédure de rotation à écrire. Une alerte d'expiration proche pourrait passer par la
  supervision existante.

## 6. Configuration de Traefik

- Le fournisseur Docker ne voit que la machine locale. Sur l'entrée, le **fournisseur fichier** décrit les services `depot`, `toutes`
  et `vm-<nom>` (§3), avec `healthCheck` sur le port `sante`. Un serveur en échec sort du tourniquet automatiquement et y revient
  au contrôle réussi suivant.
- Les routeurs reprennent un par un ceux de `docker-compose.yml` (mêmes intergiciels, priorités, débits, plafonds de corps), mais
  aiguillés par préfixe :
  - `PathRegexp` pour les routes d'un document ;
  - `depot` pour les dépôts ;
  - `toutes` pour le reste.
- **Toutes les routes d'un document passent par un routeur à préfixe**. Les préfixes inconnus aboutissent au même 404 qu'un document
  inconnu (§2).
- Le fichier est **généré** depuis la liste des VM (nom, adresse, préfixe) par un script versionné et vérifié par un test ; il refuse
  les doublons (§2). Un test
  compare ses routeurs à ceux du compose, pour qu'aucune route ne soit oubliée. Traefik recharge le fichier à chaud.
- VM arrêtée : `vm-<nom>` n'a plus de serveur et répond 503. Le même intercepteur `errors` sert alors « document indisponible :
  le serveur qui le traitait est arrêté, déposez-le à nouveau ». Ses agents ont un message clair, les autres ne voient rien.

## 7. Journaux et audit (réponse : journaux locaux de référence, collecte par l'outil de l'établissement)

- **Les journaux locaux font foi** : journal d'audit (`/var/log/anonymiseur-audit`), journal des événements, journaux d'`app`.
  - Chaque ligne porte **l'identifiant de la VM** : nouveau réglage `VM_NAME`, un nom d'exploitation comme `trt-1`. Ce n'est pas
    le préfixe de routage, pour que les journaux restent lisibles.
  - Vide quand N = 1 : lignes inchangées.
  - Les lignes restent sans contenu, comme aujourd'hui (métadonnées seulement, test des journaux de clôture).
- **Collecte** par l'outil de l'établissement (agent de collecte, rsyslog, SIEM) sur chaque VM. Aucun envoi écrit par nous : l'ancien
  commit « envoi syslog » de l'étude est retiré. À ajouter au dossier de pilote, pour la DSI :
  - fichiers et volumes à collecter ;
  - format des lignes et champ `vm` ;
  - rétention ;
  - horloges synchronisées (NTP), pour corréler les VM.
- **Ce que devient `/api/audit`** : une consultation de dépannage, **VM par VM**.
  - Validé : avec N > 1, la route exige `?vm=<nom>`. L'entrée l'aiguille par la règle `Query(vm, <nom>)` vers `vm-<nom>`.
  - Sans paramètre, ou avec un nom inconnu, la réponse est un 400 clair qui renvoie à l'outil de collecte.
  - La réponse indique la VM lue. Contrôle d'accès inchangé (`AUDIT_ADMIN_GROUPS`, D-086).
  - Elle ne présente jamais une vue partielle comme complète. Pas d'agrégation par l'entrée : elle ajouterait des appels entre VM.
  - N = 1 : inchangée, sans paramètre.
- **Alertes** : par VM, avec le nom de la VM dans le syslog.
- **`/metrics`** (décidé) : collecté **directement sur chaque VM** par l'outil de la DSI, sur le réseau d'administration, **jamais par
  l'entrée**.
  - Troisième point d'entrée du Traefik local, `mesures` (:8445), lié à l'adresse d'administration : `/metrics` seulement, TLS, liste
    blanche de l'adresse du collecteur (l'intergiciel `metrics-allowlist` d'aujourd'hui).
  - `/metrics` n'existe ni sur `requetes`, ni sur l'entrée (404) : test prévu.
  - Aucune donnée de contenu ni d'identité (`metrics.py`) ; le collecteur ajoute le nom de la VM.

## 8. Exploitation

- **Ajouter une VM** : déployer la pile de traitement (même `.env`, même condensat d'image), générer son certificat, l'ajouter à la
  liste de l'entrée (fichier Traefik rechargé à chaud).
- **Vider une VM** avant mise à jour : poser l'indicateur de vidange (§3). `/health/depot` échoue, la VM sort du service `depot` au
  contrôle suivant (5 s), ses routes `vm-<nom>` restent jusqu'à la fin des révisions (au plus `JOB_REVIEW_TTL_SECONDS`, 1 h, ou
  moins quand la dernière révision se termine : nombre de documents ouverts lisible par l'exploitant). Puis arrêt, mise à jour,
  retrait de l'indicateur.
- **VM d'entrée : point de panne unique.** Si elle s'arrête, plus aucun agent n'accède au service ; les révisions en cours restent en
  mémoire sur les VM de traitement et se retrouvent si l'entrée revient avant `JOB_REVIEW_TTL_SECONDS` (1 h).
  - Recours : la **haute disponibilité de l'hyperviseur** (redémarrage automatique sur un autre hôte), et une sauvegarde de la VM. Elle
    ne garde aucun document : la réinstaller depuis sa configuration et ses secrets suffit.
  - Écarté : deux entrées avec une adresse virtuelle. L'objectif est la capacité, pas la reprise sur panne (D-095), et les limites de
    débit seraient comptées deux fois.
- **Mise à jour : deux versions en service en même temps** pendant la vidange, jusqu'à 1 h par VM. Effets :
  - *Empreinte de détection* (`detection_config` de `/api/v1/version`) : deux agents, ou deux documents d'un même agent, peuvent être
    analysés avec des règles différentes. Un document n'en voit qu'une : analyse, révision et génération restent sur sa VM. Le journal
    d'audit porte le nom de la VM : on sait quelle version a traité quoi.
  - *API texte* : deux requêtes successives d'un même prompt peuvent tomber sur deux versions. L'extension pseudonymise localement à
    partir d'une seule réponse d'analyse : pas de mélange dans un prompt.
  - *Contrat d'API* : l'extension valide strictement les réponses et refuse en bloc une réponse inconnue. Règle : une version ne fait
    qu'**ajouter**, sur demande explicite du client (comme `?progress=1`) ; l'extension est mise à jour **après** toutes les VM.
  - *Page web* : son JavaScript vient de la VM du document, donc de la même version. Seule la page d'accueil peut venir d'une autre :
    le formulaire de dépôt garde ses champs d'une version à la suivante.
  - Un changement qui ne respecte pas ces règles (contrat rompu, ou correctif d'un faux négatif à appliquer partout d'un coup) impose
    une **fenêtre de maintenance**, toutes les VM vidées ensemble.
- **Versions identiques hors mise à jour** : `/api/v1/version` de chaque VM comparé par un script de l'entrée (empreinte, versions de
  l'analyseur) ; un écart qui dure plus que la vidange est signalé.
- **Secrets** : certificats distribués par la procédure de déploiement (pas de gestionnaire de secrets imposé) ; secret de passerelle
  généré sur chaque VM, jamais distribué ; sauvegarde des journaux par VM.

## 9. Dimensionnement pour 50 agents (mesuré le 2026-12-24, D-097)

Profil : 50 agents, chacun 1 prompt par minute et 1 document de 10 pages toutes les 10 minutes (30 % de pages numérisées), quelques
documents de 50 et 100 pages, relecture de 10 minutes ; pointe à trois fois ce débit pendant 15 minutes (environ 15 documents et 180 pages par
minute, 150 documents ouverts ensemble).

| Une VM de 8 vCPU / 16 Go, `app` à | Prêt, 95e centile : moyen, pointe | Dépôts refusés : moyen, pointe | Prompts, 95e centile, pointe | Pages par minute, pointe | CPU d'`app`, pointe |
|---|---|---|---|---|---|
| 4 CPU, 4 Go, 3 analyses | 15,1 s, 192 s | 0, 92 | 0,10 s | 135 | 3,4 |
| **6 CPU, 8 Go, 5 analyses** | **12,1 s, 40,3 s** | **0, 0** | **0,14 s** | **175** | **5,0** |

La seconde configuration tient l'objectif (60 s, aucun refus au débit moyen, prompts sous 1 s). Elle traite 175 pages par minute pour
environ 180 demandées : **la pointe de 50 agents est proche de ce que cette VM peut faire**. L'analyseur n'utilise que 0,3 CPU.

## 10. Estimation, risques, commits, pentest

- **Estimation** : 5 à 7 jours de travail (aiguillage et routes, TLS mutuel, configuration Traefik générée, santé de dépôt,
  vidange et pages d'erreur, bancs à 2 instances, test de charge, documentation FR/EN), plus le temps des VM réelles.
- **Risques** : Traefik fichier mal tenu (routes oubliées : test de comparaison avec le compose, §6) ; quotas par VM moins
  prévisibles au-delà de 3 documents (§4) ; fenêtre de 5 s où une VM pleine reçoit encore des dépôts (second envoi) ; intercepteur
  `errors` qui masque les 503 propres à `app` ; certificats à renouveler ; collecte des journaux à la charge de la DSI.
- **Plan des commits** : (1) identifiant à préfixe de VM et `POST /api/finalize/{job_id}` (N = 1 inchangé) ; (2) configuration
  Traefik fichier générée, contrôles de santé ; (3) TLS mutuel entrée → VM (Traefik local, points d'entrée `requetes` et `sante`) ; (4) `/health/depot`, vidange,
  `/erreur/plein`, `Retry-After` du 503, `VM_NAME` dans les journaux et `/api/audit?vm=` ; (5) bancs à deux instances (isolement, routes, effacements, connexion directe refusée, certificats, arrêt brutal) ;
  (6) test de charge ; (7) documentation.
- **Périmètre du pentest** : nouvelle liaison entrée → VM (TLS mutuel, autorité interne), aiguillage par préfixe (énumération,
  préfixe forgé, 404 identiques), route de génération déplacée, routes de santé et d'erreur jamais joignables par un agent, intercepteur `errors`, VM arrêtée,
  configuration Traefik générée, vidange, `/api/audit?vm=`.

## 11. Comparaison : une seule VM plus grande pour la pointe de 50 agents

| | Une VM plus grande | Entrée + 2 VM de traitement |
|---|---|---|
| Machines | 1 × 8 vCPU / 16 Go (`app` 6 CPU / 8 Go, 5 analyses, `MAX_PENDING_JOBS` 150), **mesuré** | entrée ~2 vCPU / 2 Go + 2 × 4 vCPU / 4–6 Go |
| Ressources totales | 8 vCPU / 16 Go | ~10 vCPU / 10–14 Go : l'entrée en plus (**estimé**) |
| Développement | **aucun** : réglages et `docker-compose.yml` seulement | 4 à 6 jours, plus les essais sur VM réelles |
| Exploitation | une machine, procédure actuelle | N + 1 machines, autorité interne et certificats, pare-feu entre VM, fichier Traefik généré, versions à garder identiques, collecte des journaux de chaque VM |
| Mise à jour | interrompt tout le monde : les révisions en cours sont perdues, donc fenêtre de maintenance | VM par VM avec vidange, sans interruption |
| Panne | toutes les révisions perdues | celles d'une VM seulement |
| Plafond de croissance | la plus grande VM disponible, et un seul processus Python : il n'a pas été le frein à 50 agents (prompts à 0,14 s en pointe, aperçus dans des processus fils depuis EXT-95) ; au-delà, **non mesuré** | ajouter des VM |
| Pentest | **périmètre inchangé** : même architecture, seuls les ressources et les plafonds changent, donc il peut commencer dès les mesures faites | nouveau périmètre (§10) : liaison en TLS mutuel, autorité interne, aiguillage par préfixe, routes de santé et d'erreur, configuration générée, vidange ; audit plus long |

**Conclusion** (D-097) :

- **Jusqu'à 50 agents, le multi-VM n'est pas nécessaire.** Une VM de 8 vCPU / 16 Go tient la pointe mesurée. Elle est retenue pour le
  pilote ; le multi-VM reste à l'état d'étude (décision du 2026-12-24).
- **Au-delà de 50 agents en pointe à trois fois le débit moyen**, cette VM ne suffit plus : sa marge de débit est presque nulle. La
  première réponse est une VM plus grande (**extrapolé** : environ 12 CPU pour `app` à 100 agents, au débit par CPU mesuré), sans changer d'architecture.
- **Le multi-VM devient nécessaire vers 100 agents** (**extrapolé**, à mesurer avant de décider) : une seule VM demanderait alors environ
  16 vCPU ou plus, 300 documents ouverts ensemble et un plafond de processus relevé (`pids`, 232 atteints sur 256 à 50 agents). Il le devient
  plus tôt si l'établissement ne fournit pas de VM de cette taille, ou s'il exige des mises à jour sans interruption.
- Sans pointe, les chiffres sont plus larges : la pointe mesurée vaut le débit moyen de 150 agents.

## Décisions prises (2026-12-24)

1. Pilote : une VM plus grande ; multi-VM gardé à l'état d'étude.
2. Seuil de « pleine » : la place d'un dépôt de taille maximale. Mesuré à 1 000 Mo : aucun refus en pointe, donc rien à revoir.
3. Un secret de passerelle par VM.
4. `/metrics` collecté directement sur chaque VM, par le réseau d'administration, jamais par l'entrée.
5. Contrôle de santé toutes les 5 s, `Retry-After: 6`, page d'erreur servie par Traefik, `/api/audit?vm=<nom>` : validés sur le principe.

## Décision à prendre si le multi-VM est lancé

- Mécanisme de vidange d'une VM (fichier lu par `app` ou autre), à l'étape B.
