# Guide de déploiement du pilote

> English version: [`pilot-deployment.md`](./pilot-deployment.md). Décisions préalables : [`preparation-pilote.md`](./preparation-pilote.md).

Installation **neuve**, distincte du laboratoire ([`deploiement-lab.md`](../deploiement-lab.md)). **Non encore éprouvé** : Entra ID, le réseau
sortant et Edge restent à valider avec la DSI.

## 1. Machine

Linux ; **8 vCPU et 16 Go de mémoire pour 50 agents** (mesuré, D-097), 4 vCPU et 8 Go au minimum pour la configuration par défaut
(`app` à 2 CPU et 2 Go). Autres tailles : « Dimensionnement », section 4. Docker et Compose à jour. Une seule pile par machine. Ports 80 et 443 ouverts aux postes des
agents, rien d'autre ; SSH réservé à l'administration.
Mémoire : prévoir un swap ou de la marge ; si `/tmp` est en mémoire (tmpfs), n'y mettre aucun gros fichier, car un manque de mémoire
arrête d'abord l'analyseur (EXT-25). Le dépôt se clone dans un dossier nommé `obfusk8` (nom du projet Compose, attendu par le
routage) ; fichiers de travail et journaux d'audit dans `/var/lib/anonymiseur/workdir` et `/var/log/anonymiseur-audit` (EXT-06). Les
images `app` et analyseur sont construites sur place, jamais tirées d'un registre (EXT-01).

## 2. Images et secrets

```sh
git clone <dépôt> obfusk8 && cd obfusk8 && git checkout <révision livrée>
docker compose -f docker-compose.yml -f docker-compose.build.yml build   # nécessite Internet : machine de construction
./generate-secrets.sh                                                    # secrets NEUFS, jamais ceux du laboratoire
cp env.fr.example .env
```

## 3. Entra ID

Une seule inscription d'application (détail : [`extension-oidc.md`](./extension-oidc.md) §6) :

| Réglage | Valeur |
|---|---|
| URI de redirection, plateforme Web | `https://<APP_DOMAIN>/oauth2/callback` |
| URI de redirection, plateforme « Single-page application » | `https://<identifiant de l'extension>.chromiumapp.org/`, une par navigateur ; exacte, **sans joker** |
| API exposée | portée `access_as_user` ; `requestedAccessTokenVersion: 2` |
| Réclamations | `email` ; groupes de sécurité (GUID), **seuls les groupes affectés à l'application** (licence P1 ; sans elle, rôles d'application : [`preparation-pilote.md`](./preparation-pilote.md) §2) |
| Secret du client | dans `secrets/oauth2_client_secret.txt` seulement |

Dans `oauth2-proxy/oauth2-proxy.cfg` : `provider = "entra-id"`, `oidc_issuer_url = "https://login.microsoftonline.com/<tenant>/v2.0"`,
`allowed_groups` avec le GUID du groupe, sans `provider_ca_files`. Garder `code_challenge_method = "S256"`.

oauth2-proxy doit joindre `login.microsoftonline.com`, **et lui seul** : réseau sortant filtré, à concevoir avec la DSI. Ne rattacher ni
`app`, ni `app-internal` à un réseau ouvert.

## 4. Configuration (`.env`)

```sh
APP_DOMAIN=<nom du service>
BIND_ADDRESS=<adresse de la machine sur le réseau des agents>
OAUTH2_PROXY_CLIENT_ID=<identifiant client>
ENABLE_EXTENSION_API=true
ENABLE_EXTENSION_OIDC=true
EXTENSION_OIDC_ISSUER=https://login.microsoftonline.com/<tenant>/v2.0
EXTENSION_OIDC_AUDIENCE=<identifiant client>
EXTENSION_ALLOWED_AZP=<identifiant client>
EXTENSION_REQUIRE_BEARER=true
EXTENSION_ALLOWED_ORIGINS=chrome-extension://<identifiant Chrome>,chrome-extension://<identifiant Edge>
ENABLE_DOCUMENTS_API=<true ou false, selon la décision>
ENABLE_MANUAL_TERMS=true      # obligatoire au pilote : sans lui, une valeur manquée dans un DOCX ou un CSV ne se rattrape pas (D-092)
ENABLE_SECURITY_EVENTS=true
SECURITY_EVENTS_RETENTION_DAYS=<durée fixée par la DPO>
AUDIT_ADMIN_GROUPS=<identifiant d'objet du groupe Entra ID autorisé à consulter l'audit ; vide = personne>
APP_CPUS=6.0                  # ces cinq lignes : 50 agents sur 8 vCPU et 16 Go ; autres tailles : tableau « Dimensionnement »
APP_MEMORY=8G
MAX_CONCURRENT_ANALYSES=5
MAX_PENDING_MB=1000
MAX_PENDING_JOBS=150
```

**Documents longs** (D-093). Valeurs par défaut de `docker-compose.yml`, réglables dans `.env` et décrites dans `env.fr.example` :
PDF jusqu'à 120 pages et 50 Mo ; coût estimé `MAX_PDF_ANALYSIS_CHARS` 400 000 (environ 120 pages de texte dense, ou 50 pages
numérisées) ; analyse arrêtée à `MAX_DETECTION_SECONDS` 300 s, sans résultat partiel ; révision gardée `JOB_REVIEW_TTL_SECONDS`
3 600 s. Mesuré au laboratoire à travers la chaîne : 100 pages denses en 44 s, 50 pages numérisées en 134 s. Garder
`OMP_THREAD_LIMIT=1` (EXT-91 : sans lui, l'OCR d'une page peut dépasser son échéance). Un plafond relevé s'accompagne du label
`upload-bodylimit` (`MAX_UPLOAD_MB` + 2 Mo).

**Documents en attente en mémoire** (D-094). `MAX_PENDING_JOBS` (20, réglable) borne leur nombre, `MAX_PENDING_MB` la mémoire
qu'ils occupent dans le service `app` (fichier, détections, zones, page de révision ; une analyse en cours compte deux fois son
fichier) : au-delà, un nouveau document est refusé aussitôt (« réessayez dans quelques minutes »), aucune révision en cours n'est
jamais supprimée. Ne relever ni
`MAX_PENDING_MB` ni `MAX_CONCURRENT_ANALYSES` sans relever la mémoire du service `app` (tableau ci-dessous). La génération du fichier final a son
propre processus, arrêté à `MAX_DETECTION_SECONDS` ; en cas d'échec, la révision est conservée (EXT-93).

**Dimensionnement** (D-096, D-097). Profil : par agent, 1 prompt par minute et 1 document de 10 pages toutes les 10 minutes (30 % de
pages numérisées), relecture de 10 minutes ; pointe : trois fois ce débit pendant 15 minutes. Objectif : 95 % des documents de 10
pages prêts en moins de 60 s à la pointe, aucun refus au débit moyen, prompts sous 1 s.

| Agents | Machine | `APP_CPUS`, `APP_MEMORY` | `MAX_CONCURRENT_ANALYSES` | `MAX_PENDING_MB` | `MAX_PENDING_JOBS` | Statut |
|---|---|---|---|---|---|---|
| 20 | 6 vCPU, 8 Go | 4.0, 4G | 3 | 400 | 60 | **Extrapolé** : 73 pages par minute à la pointe, 135 mesurées à cette taille |
| **50** | **8 vCPU, 16 Go** | **6.0, 8G** | **5** | **1000** | **150** | **Mesuré** : 95e centile 12,1 s au débit moyen, 40,3 s à la pointe ; aucun refus ; prompts 0,14 s |
| 100, sans pointe | 8 vCPU, 16 Go | 6.0, 8G | 5 | 1000 | 150 | **Extrapolé** : débit inférieur à la pointe mesurée |
| 100, avec pointe | plus d'une VM de cette taille, ou une VM bien plus grande | – | – | – | – | **Non mesuré** : environ 360 pages par minute, 175 mesurées ([étude multi-VM](etude-multi-vm.md)) |

Avec ces réglages, le pire cas mémoire mesuré laisse au moins 25 % de la mémoire d'`app` libre (à 4 Go, estimé en partie). À 50 agents, la pointe est proche du débit
maximal de la machine. L'analyseur garde 1,5 CPU et 2 Go (0,3 CPU utilisé). `MAX_PENDING_JOBS` au-delà de 150 demande de relever aussi
`pids` dans `docker-compose.yml` (232 atteints sur 256). `MAX_CONCURRENT_PREVIEWS` (2) : aperçus de pages préparés en même temps.
**Adresse commune** (NAT, Citrix) : les limites de débit web par adresse sont réglées pour la pointe de 50 agents derrière une même
adresse ; au-delà, relever `upload-ratelimit` et `preview-ratelimit`, jamais les limites par agent (`-user-`).

Ne **pas** définir `COMPOSE_PROFILES` : `lab` démarrerait Keycloak. **Certificats** : ceux de l'établissement, dans `traefik/certs/`, déclarés
dans `traefik/dynamic/` à la place de `lab-tls.yml`.

## 5. Extension

Construction : `tools/run.sh build-prod config/<établissement>.json` (dépôt de l'extension ; modèle
`config/production.entra.example.json`). Elle refuse le mode `session` et un émetteur sans HTTPS.

| Navigateur | Installation | Réglages par stratégie |
|---|---|---|
| **Edge** | `ExtensionInstallForcelist`, **hébergement interne** : paquet signé avec la clé de l'établissement, manifeste de mise à jour interne | `ExtensionSettings`, puis `3rdparty` |
| **Chrome** | Idem | Idem |
| **Firefox ESR** (si retenu) | `policies.json` : `ExtensionSettings`, UUID fixé, `xpinstall.signatures.required` à `false` si le paquet n'est pas signé | `3rdparty` |

**Distribution interne** (Edge, Chrome ; décision D-087, outil de l'extension D-033). Postes **joints à un domaine Active Directory**
sous Windows (Chrome : aussi Azure AD / Entra ID ou Chrome Enterprise Core ; Edge : à vérifier pour un poste joint à Entra ID seulement),
gérés par MDM sous macOS ; sinon, l'installation forcée hors boutique est refusée par le navigateur.
1. Clé de l'établissement, hors de tout dépôt, gardée et sauvegardée (sa perte change l'identifiant) :
   `openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out obfusk8-extension.pem && chmod 600 obfusk8-extension.pem`.
2. Dans le dépôt de l'extension : `tools/run.sh build-prod config/<établissement>.json`, puis
   `tools/run.sh pack-crx <clé> https://<serveur interne>/obfusk8/ <dossier> --allowed-origins "<EXTENSION_ALLOWED_ORIGINS>"`
   (la première fois, sans `--allowed-origins` : l'outil donne l'identifiant, à reporter dans `EXTENSION_ALLOWED_ORIGINS` et dans l'URI
   de redirection d'Entra ID, §3 ; ensuite, avec `--expect-id <identifiant>`).
3. Déposer `obfusk8-<version>.crx` et `update.xml` sur un serveur HTTPS interne joignable des postes ; servir le `.crx` avec le type
   `application/x-chrome-extension`.
4. Stratégies : `ExtensionInstallForcelist` (`<identifiant>;https://<serveur interne>/obfusk8/update.xml`) et `ExtensionSettings`
   (`force_installed`, `update_url`, `override_update_url`), modèles dans `policies/` (JSON pour Linux, `.reg` pour Windows), à
   reprendre dans une GPO ou un profil Intune.
5. Mise à jour : version plus élevée, même clé, nouveaux fichiers déposés ; les navigateurs suivent `update.xml`.

Réglages : `enforcementMode` (`guided`, `warned`, `forced`), `enforcementSites`, `idleMinutes` (à raccourcir sur un poste partagé). Une
stratégie ne peut que durcir. Pour Firefox, ajouter `moz-extension://<UUID fixé>` à `EXTENSION_ALLOWED_ORIGINS` et l'URI de retour calculée
([`extension-oidc.md`](./extension-oidc.md) §5). **Clé de signature** (Edge et Chrome) : elle fixe l'identifiant de l'extension
(`EXTENSION_ALLOWED_ORIGINS`, URI de redirection d'Entra ID) ; la garder hors du serveur et la sauvegarder, sa perte change l'identifiant.
Test manuel obligatoire avant ouverture : Edge, et Firefox s'il est retenu.

## 6. Contrôles avant ouverture

```sh
docker compose up -d
docker compose ps --format '{{.Service}} {{.Image}}'       # ni keycloak, ni image « avant-* »
grep -c '^COMPOSE_PROFILES' .env                           # 0
grep -rn 'lab.local' .env oauth2-proxy traefik/dynamic     # aucune ligne
ss -tlnp | grep -E ':(80|443|8080) '                       # 80 et 443, sur BIND_ADDRESS seulement
docker compose exec app grep Seccomp: /proc/1/status       # 2 (profil bloquant)
docker compose exec app printenv ENABLE_MANUAL_TERMS       # true
openssl s_client -connect <APP_DOMAIN>:443 -servername <APP_DOMAIN> </dev/null 2>/dev/null | openssl x509 -noout -issuer -enddate
```

- [ ] Un agent du groupe se connecte ; un compte hors du groupe est refusé.
- [ ] Un document fictif est analysé, relu, téléchargé ; aucun mot du document dans `docker compose logs`.
- [ ] Dans un DOCX fictif, un texte non détecté est sélectionné puis « Masquer partout » : le nombre d'occurrences s'affiche, et le
      texte est absent du fichier téléchargé (interface web, et onglet Documents de l'extension s'il est ouvert).
- [ ] L'extension se connecte, analyse un prompt ; un collage brut est bloqué en mode forcé.
- [ ] `/metrics` et `/api/v1/version` refusés sans connexion depuis un poste.
- [ ] Aucun compte de test dans le groupe autorisé ; aucun secret du laboratoire.
- [ ] Sauvegarde du journal d'audit, de `.env` et de `secrets/` programmée, et une restauration essayée.

## 7. Maintien en condition de sécurité

Veille mensuelle, et immédiate pour un avis HIGH ou CRITICAL sur un composant exposé. Rôles, délais et procédure :
[`preparation-pilote.md`](./preparation-pilote.md) §8. Commandes : [`maintenance-dependances.md`](./maintenance-dependances.md).

Étiqueter **avant** chaque mise à jour, pour pouvoir revenir en arrière :

```sh
for s in app presidio-analyzer traefik oauth2-proxy docker-socket-proxy; do
  docker tag "$(docker inspect --format '{{.Image}}' obfusk8-$s-1)" obfusk8-local:avant-<date>-$s; done
# retour arrière : surcharge sur le modèle de docker-compose.rollback-final6.yml
docker compose -f docker-compose.yml -f docker-compose.rollback-<date>.yml up -d
```

État des vulnérabilités au jour de la livraison : [`DEPENDENCIES.md`](./DEPENDENCIES.md), dernier contrôle le **2026-12-22**.
