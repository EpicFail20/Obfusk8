<p align="center"><img src="docs/logo-badge.svg" width="120" alt="Obfusk8"></p>

# Obfusk8 — anonymisation de documents et de prompts, auto-hébergée

🇫🇷 Français | 🇬🇧 [English](./README.en.md)

Obfusk8 détecte et caviarde les informations personnelles (noms, dates, identifiants, adresses…) dans des **documents** (PDF, DOCX, CSV,
images PNG et JPEG, avec OCR) et dans des **prompts** destinés à un service d'IA, grâce à une extension de navigateur. Tout tourne sur
votre serveur, **sans accès à Internet** : aucune donnée n'est envoyée à un tiers. La détection repose sur
[Presidio](https://github.com/microsoft/presidio) et des reconnaisseurs propres au projet ; une **révision humaine** est obligatoire
avant chaque résultat.

> ⚠️ **Avant tout usage sur des données réelles**, lisez [`SECURITE.fr.md`](./SECURITE.fr.md) : protections en place, limites connues et
> points qui restent sous votre responsabilité (certificat TLS, pentest, supervision). État du projet : **prototype**, avant pilote et
> pentest.

## Pour qui

Un établissement (hôpital, administration, entreprise) dont les agents manipulent des données sensibles, notamment médicales, et veulent
les partager ou les soumettre à une IA sans les exposer. Chaque public trouve son point d'entrée dans le tableau [Documentation](#documentation).

## Fonctionnalités

- **Documents** dans l'interface web ou l'onglet Documents de l'extension : détection, **écran de révision** (accepter, ignorer, ajouter),
  caviardage réel (texte retiré, pixels noircis), purge des métadonnées et du contenu caché ; pages numérisées et photos lues par OCR.
- **Prompts** dans l'extension (Chrome, Edge, Firefox) : pseudonymisation par marqueurs `⟦TYPE_N⟧`, puis restauration locale de la
  réponse de l'IA ; mode guidé, averti ou forcé selon l'établissement.
- **Thèmes de détection** (médical, informatique, comptabilité) ; aucun réglage côté client ne peut affaiblir la détection.
- **Authentification déléguée** à un fournisseur OIDC (Entra ID, Okta, Keycloak…) par oauth2-proxy ; journal d'audit sans contenu.
- **Durcissement** : conteneurs en lecture seule, profil seccomp bloquant, images épinglées par condensat, limites de débit et de taille.

## Architecture en une figure

```
 Navigateur ─┐                                   ┌─ Fournisseur d'identité (OIDC)
 Extension ──┴─► Traefik (TLS, limites) ─► oauth2-proxy ─┘
                        │
                        ▼
                 app (FastAPI, seccomp) ─► presidio-analyzer        (aucun accès à Internet)
```

Détail des composants, des flux, du modèle de menace et des mesures de sécurité : [`docs/architecture.md`](./docs/architecture.md).

## Démarrage du laboratoire

Prérequis : Docker ≥ 24.0 et Compose ≥ v2.20 ; une VM d'au moins **4 vCPU et 8 Go** ; un nom de domaine interne. Le guide complet, pas à
pas (Keycloak de laboratoire, certificat, extension) : [`deploiement-lab.md`](./deploiement-lab.md).

```bash
git clone https://github.com/EpicFail20/obfusk8.git && cd obfusk8
cp env.fr.example .env           # puis renseignez .env (chaque variable y est documentée)
./generate-secrets.sh
docker compose -f docker-compose.yml -f docker-compose.build.yml build   # images app et analyseur, construites localement
docker compose --profile lab up -d                                       # profil lab : Keycloak de laboratoire, jamais en production
docker compose ps
```

Puis ouvrez `https://<votre-domaine>` : vous êtes redirigé vers le fournisseur d'identité. Le secret du client OIDC va dans
`secrets/oauth2_client_secret.txt`, **jamais** dans `.env`. Un pilote est une installation neuve, sans Keycloak ni secret du laboratoire :
[`docs/deploiement-pilote.md`](./docs/deploiement-pilote.md).

**Configuration** : tout passe par `.env` ([`env.fr.example`](./env.fr.example), [`env.en.example`](./env.en.example)). Les plafonds
`MAX_*` ont des valeurs sûres par défaut ; les fonctions de l'extension (`ENABLE_EXTENSION_API`, `ENABLE_EXTENSION_OIDC`,
`ENABLE_DOCUMENTS_API`) sont désactivées par défaut ; antivirus ICAP (`AV_*`, `ICAP_*`) et alertes syslog (`ALERT_SINK`,
`SYSLOG_HOST`) sont facultatifs. Fournisseur d'identité de l'établissement (Entra ID, Okta…) : aucune ligne de code à changer, voir
[`deploiement-lab.md`](./deploiement-lab.md#déploiement-réel-fournisseur-didentité-de-létablissement). **Thèmes** : fichiers JSON de `app/themes/` ([`docs/architecture.md`](./docs/architecture.md#4-détection)).

## Documentation

| Vous êtes | À lire |
|---|---|
| Utilisateur | [`guide-utilisateur-fr.md`](./guide-utilisateur-fr.md) |
| DSI, administrateur | [`deploiement-lab.md`](./deploiement-lab.md), [`docs/deploiement-pilote.md`](./docs/deploiement-pilote.md), [`docs/preparation-pilote.md`](./docs/preparation-pilote.md), [`docs/extension-oidc.md`](./docs/extension-oidc.md) |
| RSSI, pentesteur | [`SECURITE.fr.md`](./SECURITE.fr.md), [`docs/architecture.md`](./docs/architecture.md), [`docs/perimetre-pentest.md`](./docs/perimetre-pentest.md), [`docs/FINDINGS.md`](./docs/FINDINGS.md) |
| DPO | [`docs/audit-identite.md`](./docs/audit-identite.md), [`docs/note-agents-evenements.md`](./docs/note-agents-evenements.md), [`docs/preparation-pilote.md`](./docs/preparation-pilote.md) §3 |
| Développeur de l'extension | [`docs/api-extension.md`](./docs/api-extension.md) (contrat de l'API) |
| Mainteneur | [`docs/architecture.md`](./docs/architecture.md), [`docs/DECISIONS.md`](./docs/DECISIONS.md), [`docs/historique.md`](./docs/historique.md), [`docs/maintenance-dependances.md`](./docs/maintenance-dependances.md), [`docs/DEPENDENCIES.md`](./docs/DEPENDENCIES.md), [`CLAUDE.md`](./CLAUDE.md) |

**Signaler une vulnérabilité** : de façon responsable, sans publication directe — voir
[`SECURITE.fr.md`](./SECURITE.fr.md#signaler-une-vulnérabilité).

## Versions

Versionnage sémantique ; historique des versions dans les [Releases GitHub](../../releases). À chaque étiquette `vX.Y.Z`, le workflow
publie `ghcr.io/epicfail20/obfusk8-app` et `ghcr.io/epicfail20/obfusk8-presidio-analyzer` (étiquettes `X.Y.Z` et `sha-<commit>`, jamais
`latest`), référencées par condensat. La version en développement (`0.2.0-dev`) n'est construite que localement et n'est pas publiée.

## Licence

GNU Affero General Public License, version 3.0 (AGPL-3.0) : voir [LICENSE](./LICENSE).

La liste de prénoms `app/name_hints_firstnames.txt` n'est **pas** sous AGPL-3.0 : elle reste sous
[Licence Ouverte / Open Licence version 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence) (Etalab). Source : INSEE,
« [Fichier des prénoms](https://www.insee.fr/fr/statistiques/8595130) » (État civil), fichier national, naissances 1900-2025, paru et mis à
jour le 16/07/2026. Transformations : prénoms rares regroupés par l'INSEE retirés, minuscules, naissances additionnées (doublons fusionnés),
prénoms d'au moins 500 naissances. Mention complète : [NOTICE](./NOTICE).
