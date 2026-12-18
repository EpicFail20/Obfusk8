# Compte rendu — phase « maintenance de sécurité » (D-065 point 4, D-066)

Date : 2026-12-18. Serveur : branche locale `feat/maintenance-2026-12` (depuis `feat/ext46`), extension : `chore/maintenance-2026-12`
(depuis `main`). Rien n'est poussé.

## 1. Départ (observé)

- **Écart signalé à l'étape A** : la phase EXT-46 n'était **ni fusionnée ni poussée** (`origin/feat/text-api` = 46e76cb, phase sur
  `feat/ext46` = ad8d444, locale) ; branche créée depuis `feat/ext46` (option validée). Extension : `main` = `origin/main`.
- Suites : `app/run-tests.sh` 817 réussis sous `app-enforce.json` ; extension `check` 145/145, `browser` 56/56, `npm audit` 0.
- Ports : 80 et 443 sur `BIND_ADDRESS` (192.168.1.35) seulement (`ss -tlnp`).
- Retour arrière : images en service étiquetées `obfusk8-local:avant-maint-<service>`, `docker-compose.rollback-maint.yml` testé dans
  les deux sens **avant le premier lot** (comptes 1 à 3 connectés, compte 4 refusé comme attendu, EXT-63, `Seccomp: 2`), puis de nouveau
  après la phase, sans Keycloak (voir § 5).
- Référence de bout en bout et des bancs : `doc-zones-20261218T131423`, `quality-20261218T122835`, `secrets-20261218T121018`,
  `latency-20261218T123426`, banc EXT-46 en processus `ext46-mots-de-fonction-final`.

## 2. Vulnérabilités HIGH et CRITICAL par image (trivy, base du jour)

| Image | Avant : total (dont corrigeables) | Après : total (dont corrigeables) | Version avant → après |
|---|---|---|---|
| `app` | 93 (**10**) | 83 (**0**) | Python 3.14.8 → 3.14.11, Debian à jour |
| analyseur | 60 (**11**) | 49 (**0**) | Python 3.14.11, Debian à jour, filelock 4.6.2, setuptools 84.2.1 |
| Traefik | 21 (**21**) | 3 (3, EXT-73) | v3.7.20 → v3.7.23 |
| docker-socket-proxy | 22 (**22**) | 3 (3, EXT-73) | v0.5.0 → 3.4 (2026-12-13) |
| Keycloak (laboratoire) | 8 (**7**) | 1 (0) | 26.8.2 → 26.8.3 |
| oauth2-proxy | 7 (**7**) | 7 (7, EXT-72) | v7.15.6 (aucune version corrective) |
| busybox (`fix-app-dirs-perms`) | 0 | 0 | 1.38.0 |
| **Total** | 211 (**78**) | 146 (**13**) | |

pip-audit (environnements installés) : `app` 0 avant et après ; analyseur 8 avis avant (filelock 7, setuptools 1), **0** après.

### Vulnérabilités restantes, toutes justifiées

- **13 « corrigeables » selon trivy, corrigeables seulement par l'amont** :
  - oauth2-proxy (7, Go) : **EXT-72**. `govulncheck -mode=binary` : 3 exposées (déni de service), 2 non atteignables, 1 peu probable ;
    levée : version compilée avec Go ≥ 1.26.12 et `x/net` ≥ 0.64.0.
  - Traefik (3) et docker-socket-proxy (3) : busybox CVE-2026-124747 (`wget` en FTP), **non atteignable** : **EXT-73** ; levée : image
    amont reconstruite.
- **Sans correctif Debian** (`affected`, `fix_deferred`) : `app` 82 HIGH et 1 CRITICAL (libxml2 CVE-2026-6653, `affected` ; libxml2,
  tesseract, expat système, util-linux, sqlite…), analyseur 49 HIGH (util-linux, sqlite, systemd, ncurses, dpkg…). Paquets à jour
  (`apt-get upgrade` à la construction) ; à revoir à chaque revue mensuelle.
- **Keycloak, laboratoire seulement** : 1 HIGH `will_not_fix` (OpenJDK, défiance des AC eMudhra) ; Keycloak sans sortie réseau.

**Critère « zéro corrigeable » de D-065 : non atteint au sens strict** (13, voir § 7, décision 1).

## 3. Lots (observé)

Un commit par lot ; détail de chacun dans `docs/DEPENDENCIES.md` (section « Phase maintenance de sécurité »).

1. **Traefik v3.7.23** (`899fa8b`) : guide de migration v3.7.21 à v3.7.23 lu, aucune option touchée chez nous ; nouvel avertissement
   « échange de clés non post-quantique » au démarrage (journal seulement) ; avertissement `aliasHeadersStrategy` préexistant (EXT-71).
2. **Bases Debian et Python 3.14.11** (`a2fee99`) : verrous inchangés (`--require-hashes` dans la nouvelle base) ; trace seccomp complète
   sous `app-audit.json` : **`sysinfo` (99) nouveau, non ajouté** (mimalloc 2.5.2, sans effet, `seccomp/README.md`) ; `detection_config`
   `0bb75f52…` → `bccc2fef…`.
3. **filelock 4.6.2, setuptools 84.2.1** (`fd8de0e`) : verrou régénéré (ensemble contraint exact), `pip check`, `check_lock.py` ;
   reproductibilité : deux constructions sans cache, même contenu installé (`db49aac9…`, 5 382 fichiers).
4. **docker-socket-proxy 3.4** (`9c598ee`) : variables et script d'entrée identiques ; sonde de 38 requêtes : mêmes réponses sur les
   chemins Docker, écritures toujours 403 ; 6 lectures `/libpod/` de nos catégories passent le filtre et reçoivent **404 du moteur
   Docker** : aucun droit effectif ajouté.
5. **Keycloak 26.8.3** (`3fd573a`) : volume sauvegardé (Keycloak arrêté), migration automatique des royaumes observée ; restriction
   d'administration vérifiée depuis une adresse hors plage (403).
6. **oauth2-proxy** (`515b666`) : aucune version corrective ; `govulncheck` ; EXT-72.
7. **Extension** (`953ece0`, dépôt de l'extension) : `node` 24.21.0 → 24.24.0 (versions de sécurité) ; extension construite **identique
   octet pour octet** ; `check` 145/145, `browser` 56/56 ; Playwright inchangé.

## 4. Bancs et bout en bout (observé)

| Mesure | Référence | Lot 2 | Lot 3 |
|---|---|---|---|
| Corpus principal, pile, chaque thème | 0,983 (17) | **identique octet pour octet** | **identique octet pour octet** |
| Secrets, pile, chaque thème | 21/21, 0 faux | 21/21, 0 faux | 21/21, 0 faux |
| Corpus dédié EXT-46 / pièges (en processus) | 515/552 / 17 sur 111 | identiques (tous les blocs du rapport) | identiques |
| Zones du flux documents (4 formats × 4 thèmes) | `131423` | 0 perdue, 0 étendue, 0 ajoutée | 0 perdue, 0 étendue, 0 ajoutée |
| p95 prompt 2 000 caractères | 76,6 ms | 78,7 ms | 74,2 ms |
| p95 `analyze` 20 000 caractères | 1 027,4 ms | 1 027,4 ms | 1 021,5 ms |

Bout en bout, à chaque lot : comptes 1 à 3, `e2e_text_api.py` 34/34, `e2e_extension_oidc.py tokens` 0 échec (43 vérifications),
`e2e_document_flow.py` 8 cas (PDF, DOCX, CSV, image ; sans thème et `medical`) `exposed=0` avec fichiers finaux téléchargés,
`check_no_content_in_logs.py` 0/633, `check_tokens_not_logged.py` 0/14, ports sur `BIND_ADDRESS` ; extension `e2e-lab` 3/3 aux lots 1 et 5.
Incident de méthode, lot 2 : 3 échecs (429) de `e2e_extension_oidc.py` lancé juste après `e2e_text_api.py`, qui sature volontairement le
seau du compte 1 ; relancé seul : 0 échec ; pause de 70 s ajoutée au script de bout en bout (hors dépôt).
Journal d'audit : `audit.log` 376 → 497 lignes, `audit-extension.log` 4 698 → 7 846 (bancs) ; rien d'effacé.

## 5. Observé et supposé

**Supposé ou non vérifié** :
- Le correctif busybox arrivera par une reconstruction amont (docker-socket-proxy chaque semaine ; Traefik à sa prochaine version).
- `govulncheck` mesure la présence des symboles vulnérables dans le binaire, pas un chemin d'appel prouvé ; l'exposition réelle (§ 2) est
  déduite de notre usage d'oauth2-proxy.
- Retour arrière de Keycloak : par restauration de la sauvegarde ; **non testé** (lancer 26.8.2 sur le volume migré l'aurait exposé).
- libxml2 système de `app` (CRITICAL sans correctif) : lxml embarque sa propre libxml2 dans sa roue ; l'usage de la bibliothèque système par
  tesseract n'est pas analysé.

## 6. Revue sécurité

Vérifié : aucun changement de détection ni d'API ; seccomp bloquant inchangé, aucun appel ajouté ; docker-socket-proxy sans droit
effectif nouveau ; administration Keycloak toujours limitée ; aucun secret ni contenu dans les journaux (outils de contrôle) ; sauvegarde
Keycloak en mode 600. Constaté au passage, hors périmètre : `~/obfusk8-backups/keycloak-data-v26-8-avant-26.8.2-20261129.tar` appartient
à root en mode 644 (répertoire en 700 : illisible par les autres comptes) ; non modifié. Ouverts : EXT-71, EXT-72, EXT-73.
À différer au pentest : déni de service d'oauth2-proxy (EXT-72) par en-têtes forgés au travers de Traefik.

## 7. Procédure de test manuel

1. `git switch feat/maintenance-2026-12`, puis `docker compose -f docker-compose.yml -f docker-compose.build.yml build --no-cache app
   presidio-analyzer && docker compose up -d` (déjà fait au laboratoire).
2. Versions en service : `docker compose ps --format '{{.Service}} {{.Image}}'` (Traefik v3.7.23, docker-socket-proxy 3.4, Keycloak
   26.8.3) ; `docker exec obfusk8-app-1 python -V` → 3.14.11 ; `docker exec obfusk8-app-1 grep Seccomp: /proc/1/status` → 2.
3. Interface web : connexion, un PDF et un DOCX caviardés, fichiers téléchargés vérifiés.
4. Extension : `git switch chore/maintenance-2026-12 && tools/run.sh build-lab oidc` (ou la branche de la phase EXT-46), recharger,
   connexion par Keycloak, analyse « salut, tu peux relancer jean dupont pour demain ? », pseudonymisation, « Tout effacer et se
   déconnecter ».
5. Retour arrière si besoin : `docker compose -f docker-compose.yml -f docker-compose.rollback-maint.yml up -d --no-deps app
   presidio-analyzer traefik docker-socket-proxy` ; Keycloak : voir l'en-tête du fichier.

## 8. Décisions qui vous reviennent

1. **Les 13 vulnérabilités « corrigeables » que seul l'amont peut corriger** (EXT-72, EXT-73) : attendre l'amont (conditions de levée
   consignées), ou produire des images dérivées (Traefik et docker-socket-proxy avec `apk upgrade`, oauth2-proxy recompilé) ; D-065 bloque
   le pilote tant qu'elles restent.
2. Cadence de veille proposée (`docs/maintenance-dependances.md` §7 et `docs/dependency-maintenance.md`) : à valider.
3. Diff de `CLAUDE.md` ci-dessous (serveur), à relire avant application.
4. Montée de Playwright de l'extension (outil de test, Node 24.20.0 inclus) : à planifier ou non.

```diff
-**Python 3.14.8 dans les deux images, défini à un seul endroit** : `x-python-base` de `docker-compose.build.yml`, argument
+**Python 3.14.11 dans les deux images, défini à un seul endroit** : `x-python-base` de `docker-compose.build.yml`, argument
 …
-Python 3.14 appelle `open` (n° 2) une fois par démarrage (mimalloc, `/proc/sys/vm/overcommit_memory`) : refusé volontairement, sans
-effet (D-053, `seccomp/README.md`). Un changement de version de Python impose la trace complète sous `app-audit.json`.
+Python 3.14 appelle `open` (n° 2) et, depuis 3.14.10, `sysinfo` (n° 99) une fois par démarrage (mimalloc) : refusés volontairement,
+sans effet (D-053, D-066, `seccomp/README.md`). Un changement de version de Python, même corrective, impose la trace complète sous
+`app-audit.json`.
 …
-`keycloak-data-v26-8` (la base H2 de développement ne se migre pas d'une version à l'autre : export puis import du royaume).
+`keycloak-data-v26-8` (la base H2 de développement ne se migre pas d'une version à l'autre : export puis import du royaume).
+Versions correctives : même volume, migration automatique (26.8.0 → 26.8.2, puis 26.8.3 le 2026-12-18) ; sauvegarde du volume avant,
+Keycloak arrêté ; un retour arrière de Keycloak passe par la restauration de cette sauvegarde.
+**Vulnérabilités** (D-065, D-066) : trivy « corrigeable » n'implique pas une image amont corrigée (EXT-72, EXT-73) ; atteignabilité
+(`govulncheck -mode=binary` pour un binaire Go) consignée dans `FINDINGS.md`, décision humaine avant tout pilote.
```

## 9. Décisions humaines du 2026-12-18 (D-067)

Les 13 vulnérabilités restantes sont acceptées en attendant l'amont, sans image dérivée (« corrigeable » = corrigé par une image amont
publiée) et revérifiées à la passe finale avant le pilote ; cadence validée pour le pilote et la production, mises à jour et évolutions
de détection reportées d'ici là à une passe unique de fin de prototype ; diffs de `CLAUDE.md` appliqués (deux dépôts) ; Playwright
reporté ; fusions préparées (avance rapide), rien n'est poussé.
