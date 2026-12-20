# Compte rendu — passe finale du prototype (2026-12-20)

Branches locales empilées, une par lot (`final/1-auth` depuis `docs/ext80-azp`, puis chaque lot depuis le précédent), dans chaque dépôt
concerné. Rien n'est poussé. Plan validé : D-078.

## Étape A — inventaire (validé le 2026-12-20)

Destinations : un lot de cette passe, « pilote » (D-045, hors de portée : DSI, DPO, RSSI, juridique, postes réels) ou « après le pilote ».

| Point | Destination |
|---|---|
| EXT-80, EXT-66 ; EXT-43 (ajouté par l'humain) | Lot 1 |
| EXT-75 ; EXT-59 (mesure mémoire) ; analyse en arrière-plan ; seuils PDF ; D-045 p.29 | Lot 2 (EXT-59 aussi pilote p.17) |
| Images insérées (détection 11) ; D-045 p.28 | Lot 3 |
| Journal des événements de sécurité (D-045 p.36) ; EXT-E-24 ; EXT-67 (accord D1) | Lot 4 |
| Détection 2, 3, 4, 5, 6, 8, 9, 10 (EXT-18, 32, 41, 42, 40, jeu indépendant, prénom seul, indices dans les documents) ; latence | Lot 5 |
| EXT-01, EXT-72, EXT-73, EXT-71 (accord D2), EXT-64 | Lot 6 |
| EXT-E-27, EXT-E-03, EXT-E-13 ; dossier pilote ; périmètre du pentest ; D-045 p.8 et 12 | Lot 7 |
| EXT-05, 25, 36, 53, 68, 70 ; EXT-E-01, 02, 05, 14, 17, 19, 20, 24, 25, 26 ; D-045 p.4-7, 9-11, 13-17, 20, 22-27, 30-35 | Pilote |
| EXT-06, EXT-19, EXT-69 ; détection 7 et 12 ; ajout d'un terme pendant la révision ; backlog de l'extension (thèmes, extrait reconnu, seuil de collage, lecture sans `blob:`) | Après le pilote |
| EXT-63 | Humain (console Keycloak) |

## Lot 1 — Authentification (`final/1-auth`, serveur)

**Fait** :
- **EXT-80** : l'application lit le client du jeton (`azp`, ou `appid` d'un jeton Entra ID v1.0) dans la charge utile déjà vérifiée par
  oauth2-proxy et le compare à `EXTENSION_ALLOWED_AZP`, sur l'API texte (`/version` compris) et l'API documents : 403
  `client_refused`, audit et métriques. Jeton illisible, sans client, ou à deux clients différents : refusé. Démarrage refusé si la liste
  est vide alors que le jeton est exigé. Tests écrits d'abord (28 en échec, puis verts) ; un test a révélé qu'un `azp` de type liste
  aurait fait tomber la route en 500 (corrigé avant le premier commit).
- **Entra ID** (vérifié à la source) : `azp` en v2.0, `appid` en v1.0 ; version fixée par l'inscription de l'API
  (`requestedAccessTokenVersion`, `2` recommandé) ; compatible avec l'inscription unique (D-045 p.24), où EXT-66 reste entier.
- **Banc `tokens`** : « audiences multiples » et l'audience d'oauth2-proxy obtenue par un autre client passent en **refus** (403 de
  l'application). EXT-66 : couvert en partie.
- **EXT-43** : observé sur oauth2-proxy 7.15.6 : le compte sans courriel vérifié reçoit déjà 403 ; deux chemins répondaient encore 500
  (`/oauth2/callback` sans paramètre ; `state` mal formé). Corrigé : middleware Traefik `auth-errors` (500 → 403, page d'erreur
  d'oauth2-proxy, aucun en-tête transmis) et pied de page qui explique les causes d'un refus (sans version, EXT-44). Test
  `benchmarks/e2e/e2e_auth_errors.py`, en échec avant, vert après.
- **Jeu indépendant** : `tools/holdout/convert.py` et sa notice.
- **Disque** : 26 étiquettes d'images supprimées (liste nominative du compte rendu de l'étape A), 2 Go libérés.

**Modifications sous accord** (D-078) :
- D4, `docker-compose.yml` : variable `EXTENSION_ALLOWED_AZP` de `app` ; étiquettes du middleware `auth-errors` sur le routeur `auth`.
- D1, `oauth2-proxy.cfg` : `footer` (texte d'explication au lieu de `-`).
- Hors dépôt : `.env` du laboratoire, `EXTENSION_ALLOWED_AZP=obfusk8-extension,obfusk8-extension-test` (copie de l'ancien :
  `~/.cache/obfusk8-firefox/env.avant-lot1`) ; image `app` reconstruite (retour arrière : `obfusk8-local:avant-final1-app`) ; `app` et
  `oauth2-proxy` recréés ; clients témoins appliqués au Keycloak du laboratoire.

**Résultats de clôture** (observé, 2026-12-20) :

| Vérification | Résultat |
|---|---|
| Suite serveur (`app/run-tests.sh`, image reconstruite) | 1 026 passés |
| `check` de l'extension | 207/207 |
| Banc `tokens` | 60/60 (dont la référence d'audience, 15 cas) |
| `e2e_auth_errors.py` | 0 échec (13 chemins sans 500, compte sans courriel 403) |
| Corpus principal | masquage 0,983 sous chaque thème (seuil 0,953) |
| Secrets | 21/21, 0 faux positif, tous thèmes |
| Zones des documents | aucune zone perdue (`doc-zones-20261220T203000` contre `doc-zones-20261219T192251`) |
| 8 cas web | 8/8, aucune valeur exposée dans les fichiers finaux |
| `e2e-lab` / `e2e-lab-firefox` | 5 + 1 lent ignoré / 3/3 par version |
| Journaux sans contenu | 0 valeur retrouvée sur 633 |

**Écarts** : `ruff` signale toujours l'`except` d'EXT-64 et l'ordre des importations de `test_documents_api.py` (antérieurs ; lot 6).
