# Option 2 de D-010 : jeton OIDC propre à l'extension

> English version: [`extension-oidc.en.md`](./extension-oidc.en.md).
> Statut (phase « option 2 », 2026-10-12, D-057) : **serveur fait et testé au laboratoire** (Keycloak), désactivé par défaut
> (`ENABLE_EXTENSION_OIDC=false`). Côté extension : stratégie `oidc` du dépôt `obfusk8-extension` (`docs/auth-oidc.md`).
> **Obligatoire avant la production** (D-045 §C point 18) ; reste à faire chez le fournisseur d'identité de l'établissement (§6).

## 1. Principe et flux

L'extension obtient **son propre** jeton d'accès auprès du fournisseur d'identité, puis l'envoie en `Authorization: Bearer <jeton>`,
**sans** cookie. Elle ne dépend plus d'un onglet obfusk8 connecté.

1. L'extension génère un vérificateur PKCE (32 octets aléatoires), son défi S256, un `state` et un `nonce`, puis ouvre
   `chrome.identity.launchWebAuthFlow` sur le point d'autorisation du fournisseur (client public, sans secret).
2. Le fournisseur authentifie l'agent et redirige vers `https://<identifiant de l'extension>.chromiumapp.org/` ; l'extension vérifie
   le `state`, échange le code (avec le vérificateur) au point de jeton par CORS (« Web origins » du client), vérifie le `nonce` de
   l'ID token et garde le jeton d'accès en mémoire (`chrome.storage.session`).
3. Chaque requête `/api/v1/` porte `Authorization: Bearer <jeton d'accès>`. Traefik (routeur `app-text`) appelle oauth2-proxy
   (`oidc-auth`), qui **vérifie le jeton** : signature (clés publiées par l'émetteur), émetteur, **audience**, expiration,
   `email_verified` (s'il est présent), groupe autorisé (`allowed_groups`).
4. oauth2-proxy répond 202 avec `X-Auth-Request-User` = `sub` du jeton ; Traefik remplace toute valeur fournie par le client, applique la
   limitation de débit par utilisateur (clé `X-Auth-Request-User`), le plafond de corps et le secret de passerelle.
5. L'application contrôle l'identité non vide (D-035), le jeton porteur si `EXTENSION_REQUIRE_BEARER=true` (§4), la règle d'origine
   (§5), puis traite la requête. L'audit porte le `sub`, jamais le jeton.

## 2. Configuration du serveur

Variables de `.env`, déclarées dans `docker-compose.yml` et `env.*.example` :

| Variable | Défaut | Rôle |
|---|---|---|
| `ENABLE_EXTENSION_OIDC` | `false` | `true` : oauth2-proxy accepte les jetons porteurs (`OAUTH2_PROXY_SKIP_JWT_BEARER_TOKENS`). `false` : en-tête `Authorization` ignoré, sessions seulement (observé : un jeton valide reçoit 401, comme avant la phase). |
| `EXTENSION_OIDC_ISSUER` | vide | Émetteur exact (réclamation `iss`). HTTPS obligatoire hors laboratoire (D-045 point 21). `true` sans émetteur : oauth2-proxy ne démarre pas (observé). |
| `EXTENSION_OIDC_AUDIENCE` | vide | Audience **exacte** des jetons émis pour obfusk8 (`OAUTH2_PROXY_EXTRA_JWT_ISSUERS=<émetteur>=<audience>`). |
| `EXTENSION_REQUIRE_BEARER` | `false` | `true` (production) : `/api/v1/` refuse toute requête sans jeton porteur (401 `bearer_required`). Exige `ENABLE_EXTENSION_OIDC=true`, sinon l'application ne démarre pas. |
| `EXTENSION_ALLOWED_AZP` | vide | Clients autorisés à obtenir le jeton (`azp` ; `appid` d'un jeton Entra ID v1.0), séparés par des virgules (EXT-80, D-077) : un jeton d'un autre client est refusé par l'application (403 `client_refused`), même avec la bonne audience. Vide avec un jeton exigé : démarrage refusé. Laboratoire : `obfusk8-extension,obfusk8-extension-test`. |

Toujours en place, quel que soit le drapeau : `OAUTH2_PROXY_BEARER_TOKEN_LOGIN_FALLBACK=false` (un jeton invalide reçoit 403 au lieu d'un
repli sur le cookie) et le middleware Traefik `strip-authorization`, qui retire `Authorization` **avant** `oidc-auth` sur les routeurs web
(`app`, `app-upload`, `app-cancel`, `app-preview`) : un jeton de l'extension n'ouvre **que** `/api/v1/`, jamais le flux documents.

**Audience, point critique.** oauth2-proxy (v7.15.5, code source lu) accepte un jeton dont l'audience est l'identifiant de son propre client
**ou** celle d'un couple `extra_jwt_issuers`. Ne jamais ajouter d'audience large (`account`, audience commune à d'autres applications) ni
`oidc_extra_audiences` : tout jeton émis pour une autre application du même émetteur serait accepté. Le premier cas (jeton émis pour le
client d'oauth2-proxy) est un risque accepté (EXT-66) : seul oauth2-proxy, qui détient le secret de ce client, peut en obtenir un.

## 3. Ce qui a été prouvé

- **Essai jetable** (étape A ; émetteur OIDC minimal et oauth2-proxy v7.15.5 sur un réseau interne) : audience `obfusk8-api` → 202 ;
  autre audience, `account`, audience absente, expiré, signature fausse, `alg: none`, autre émetteur, `email_verified=false` → 403 ;
  sans groupe autorisé → 401 ; jeton sans `sub` ni courriel → 202 **sans identité** : refusé par l'application (D-035, 403).
- **Bout en bout au laboratoire**, vrais jetons Keycloak (`benchmarks/e2e/e2e_extension_oidc.py`, 40 vérifications, plus les modes
  `expired`, `require-bearer` et `ratelimit`) :
  - client : PKCE `plain` et requête sans défi refusés, URI de redirection différente refusée, code à usage unique, aucun jeton de
    rafraîchissement, CORS accordé à l'origine de l'extension, renouvellement silencieux (`prompt=none`) avec la session du fournisseur,
    `login_required` sans elle ;
  - serveur : jeton valide servi ; jeton d'une **autre application du même émetteur** (audience `autre-application`), ID token de
    l'extension, signature ou charge utile altérées, émetteur imposteur, chaîne quelconque → 403 ; jeton expiré → 403 ; ni jeton ni
    cookie → 401 ; jeton seul sur l'interface web, le dépôt, l'aperçu ou l'annulation : traité comme anonyme ;
  - identité : même `sub` pour le cookie et le jeton (Keycloak), un seul seau de limitation de débit (429 après la rafale), audit au `sub` ;
  - `EXTENSION_REQUIRE_BEARER=true` : cookie refusé sur l'API (401), jeton servi, interface web par cookie inchangée ;
  - aucun fragment de jeton dans les journaux des six conteneurs ni dans les deux journaux d'audit
    (`benchmarks/e2e/check_tokens_not_logged.py`).

## 4. `EXTENSION_REQUIRE_BEARER`

Avec le cookie, toute extension du navigateur qui a une permission d'hôte sur le serveur pourrait appeler l'API au nom de l'agent (D-054).
En production, l'API n'accepte donc que le jeton de l'extension : une requête qui atteint l'application avec `Authorization: Bearer …` a
forcément été authentifiée par ce jeton, puisqu'oauth2-proxy refuse tout en-tête invalide sans repli sur le cookie. Plusieurs en-têtes
`Authorization` : refus (oauth2-proxy n'a vérifié que le premier).

## 5. Règle d'origine (D-054 point 6) : conservée

Elle reste appliquée telle quelle aux requêtes avec jeton : POST avec l'`Origin` d'une extension autorisée, `GET /version` sans `Origin`
accepté. Chrome envoie toujours cette origine depuis l'extension : aucun coût, et une défense en profondeur. Avec
`EXTENSION_REQUIRE_BEARER=true`, la vraie protection contre les autres extensions devient l'absence de cookie accepté sur l'API.
**Firefox** (D-074) : l'origine `moz-extension://<UUID>` est fixée par la stratégie d'entreprise (préférences
`extensions.webextensions.uuids` et `extensions.webextensions.keepUuidOnUninstall`) et listée exactement ; une telle origine n'est
acceptée qu'avec un jeton, quelle que soit la valeur d'`EXTENSION_REQUIRE_BEARER` (contrat §8.1). Chez le fournisseur, le même client
reçoit l'URI de redirection Firefox `https://<SHA-1 en hexadécimal de l'identifiant Gecko>.extensions.allizom.org/` (fixe pour un
identifiant donné, calculée par Firefox, `identity.getRedirectURL()`) et l'origine web `moz-extension://<UUID fixé>` (échange du code par
CORS, sans permission d'hôte sur le fournisseur). Laboratoire : `keycloak/lab/obfusk8-extension-client.json` (identifiant
`obfusk8-lab@obfusk8.lab.local`). Vérifié sur la pile (2026-12-20) : un autre UUID ne peut ni échanger un code (Keycloak refuse
l'origine) ni utiliser un jeton valide (403 `origin_refused`).

**URI de retour de production, sans joker** : l'URI exacte, barre finale comprise, calculée à partir de l'identifiant Gecko de
l'établissement (`gecko.id` de la construction ; exemple fictif ci-dessous) :

```sh
printf '%s' 'obfusk8@etablissement.example' | sha1sum | cut -c1-40
# URI de retour : https://<ces 40 caractères>.extensions.allizom.org/
```

```powershell
$id = 'obfusk8@etablissement.example'
-join ([Security.Cryptography.SHA1]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($id)) | ForEach-Object { $_.ToString('x2') })
```

`printf` et non `echo` (le saut de ligne fausserait la somme) ; hexadécimal en minuscules. Contrôle : `obfusk8-lab@obfusk8.lab.local`
donne `0ec2d7d6850e20579e27250dc9f70b6655a13b56` (URI du laboratoire). Vérification dans Firefox, extension installée : la valeur de
`browser.identity.getRedirectURL()` dans la console d'une page de l'extension. Aucune URI de redirection ne contient `*` (test
`app/tests/test_keycloak_lab_clients.py` du serveur pour le laboratoire).

## 6. Fournisseur d'identité

### Keycloak du laboratoire (reproductible)

```bash
keycloak/lab/apply-clients.sh   # pile du laboratoire démarrée (profil lab)
```

Le script (re)crée exactement, dans le royaume `lab`, les clients décrits par les fichiers versionnés de `keycloak/lab/` :
- `obfusk8-extension` : public, flux standard seul, PKCE S256 exigé, URI de redirection exacte
  `https://glaimpfdmfkidcgalcblojmkomplcgpa.chromiumapp.org/`, « Web origins » `chrome-extension://glaimpfdmfkidcgalcblojmkomplcgpa`,
  audience `obfusk8-api` (jeton d'accès seulement), portées `basic`, `email`, `groups` (pas `roles`, qui ajouterait `aud: account`),
  jeton d'accès de 5 min, **aucun jeton de rafraîchissement** (D-057 point 5) ;
- `obfusk8-extension-test` : **copie de `obfusk8-extension` pour les tests de bout en bout de l'extension** (laboratoire seulement,
  jamais en production) : mêmes URI, origines, audience et PKCE, jeton d'accès de **120 s** (l'extension renouvelle quand il reste
  moins de 60 s ; un jeton de 60 s naîtrait « renouvelable »). Ses jetons sont acceptés sans aucun changement du serveur (audience
  `obfusk8-api`, seule vérifiée par oauth2-proxy ; `azp` vaut `obfusk8-extension-test`). Test : `app/tests/test_keycloak_lab_clients.py` ;
- `obfusk8-test-autre-application` : **témoin de test**, audience `autre-application`, pour prouver qu'un jeton d'une autre application
  est refusé. N'est accepté par rien.
- **Témoins de la référence d'audience** (D-076, laboratoire seulement) : `obfusk8-test-sans-audience`, `-audience-account`,
  `-audiences-multiples`, `-audience-proxy`, `-sans-groupe`, `-courriel-non-verifie`, `-sans-identite` : un jeton signé par cas, rejoué
  par le mode `tokens` de `benchmarks/e2e/e2e_extension_oidc.py` (attendus : D-076 ; deux sont acceptés, EXT-66 et EXT-80).

Le client d'oauth2-proxy (`anonymiseur-app`) n'est jamais modifié. Le mot de passe administrateur est lu dans le conteneur, jamais affiché.
`.env` du laboratoire : `ENABLE_EXTENSION_OIDC=true`, `EXTENSION_OIDC_ISSUER=https://keycloak.lab.local/realms/lab` (HTTPS par Traefik depuis D-062),
`EXTENSION_OIDC_AUDIENCE=obfusk8-api`, `EXTENSION_REQUIRE_BEARER=false` (l'extension en mode `session` reste utilisable).

### Entra ID (à configurer chez l'établissement, non fait ; à valider avec la DSI, D-058)

**Cible : une seule inscription d'application** pour oauth2-proxy et l'API. Chez Entra ID, le `sub` est propre à chaque application
(EXT-68) : avec une seule inscription, le cookie (ID token d'oauth2-proxy) et le jeton de l'extension (jeton d'accès pour l'API)
portent le **même** `sub` (supposé d'après la documentation Microsoft, à vérifier avec un compte de test chez l'établissement).
Configuration attendue de cette inscription :
- **Plateforme Web** (oauth2-proxy, client confidentiel) : URI de redirection `https://<APP_DOMAIN>/oauth2/callback`, secret dans
  `secrets/oauth2_client_secret.txt` (jamais dans l'extension).
- **Plateforme « Single-page application »** (extension, sans secret, PKCE) : une URI de redirection
  `https://<identifiant de l'extension>.chromiumapp.org/` par identifiant d'extension (hébergement interne, identifiant fixé par la clé de signature de l'établissement) ; l'échange du code
  par CORS depuis la page de l'extension suppose cette plateforme (supposé, à valider).
- **Exposer une API** : URI d'ID d'application (par exemple `api://<identifiant client>`) et une portée déléguée `access_as_user` ;
  jetons d'accès en version 2 (`requestedAccessTokenVersion: 2` dans le manifeste) : `aud` = **identifiant client (GUID)** de
  l'inscription.
- **Consentement** : consentement administrateur pour la portée `access_as_user` (l'application s'appelle elle-même) ; affectation des
  utilisateurs ou du groupe autorisé.
- **Réclamations facultatives** : `email` (ID token et jeton d'accès) ; groupes de sécurité (`groupMembershipClaims`), en **GUID**,
  d'où `allowed_groups` en GUID.
- **Serveur** : `oidc_issuer_url` et `EXTENSION_OIDC_ISSUER` = `https://login.microsoftonline.com/<tenant>/v2.0` ;
  `EXTENSION_OIDC_AUDIENCE` = identifiant client de l'inscription (le même que celui d'oauth2-proxy : le jeton de l'extension passe alors
  par le vérificateur principal d'oauth2-proxy, cas d'EXT-66, accepté) ; `EXTENSION_REQUIRE_BEARER=true` ;
  `EXTENSION_ALLOWED_AZP` = identifiant client de l'inscription (D-077 ; l'application lit `azp` dans un jeton v2.0, `appid` dans un
  jeton v1.0 : la version est fixée par `requestedAccessTokenVersion` de l'inscription de l'API, `2` recommandé). Avec l'inscription
  unique, oauth2-proxy et l'extension partagent cet identifiant : EXT-66 n'y est pas couvert par cette vérification.
- **Extension** (configuration de production) : `oidc.clientId` = identifiant client de l'inscription, `oidc.audience` = même valeur,
  `oidc.scopes` = `["api://<identifiant client>/access_as_user"]` (sans cette portée, Entra ID délivre un jeton pour Microsoft Graph,
  refusé par le serveur).

**Repli** (si l'inscription unique n'est pas retenue) : deux inscriptions (oauth2-proxy ; API et extension), donc **deux pseudonymes par
agent** (`sub` du cookie dans `audit.log`, `sub` du jeton dans `audit-extension.log`). La ré-identification doit couvrir les deux (journaux
de connexion du fournisseur par application) ; quotas de documents et limitations de débit sont comptés séparément (flux documents par
cookie, API texte par jeton en production).

- **Réseau** : oauth2-proxy doit joindre les clés publiques du fournisseur (accès sortant de D-046 / D-045 §C point 4).

## 7. Identité et audit

Voir [`audit-identite.md`](./audit-identite.md) : l'identité de tous les flux est le `sub` (D-057 point 9), l'audit est donc
pseudonymisé ; procédure de ré-identification pour la DPO.
