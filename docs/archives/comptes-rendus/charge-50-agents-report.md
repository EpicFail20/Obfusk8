# Test de charge à 50 agents et correctifs (2026-12-24)

Branches `perf/charge-50-agents` (mesures, plafonds, D-096) puis `fix/charge` (EXT-95 à EXT-98, dimensionnement, D-097). VM de laboratoire :
8 vCPU, 15 Gio, sans swap ; toute la pile, Keycloak et le générateur de charge sur la même machine. Données synthétiques.

**Une VM suffit-elle pour 50 agents ?** Oui : 8 vCPU et 16 Go, `app` à 6 CPU, 8 Go et 5 analyses. À la pointe, elle est proche de son débit
maximal.

## Observé

Profil : 50 comptes, chacun 1 prompt par minute et 1 document toutes les 10 minutes (10 pages, 30 % numérisées ; quelques 50 et 100
pages), relecture de 10 minutes ; 10 min 30 de mise en régime, 10 minutes au débit moyen, 15 minutes à trois fois ce débit.

| Mesure (95e centile sauf mention) | 4 CPU, 4 Go, avant | 6 CPU, 8 Go, avant | 4 CPU, 4 Go, après | **6 CPU, 8 Go, après** |
|---|---|---|---|---|
| Document de 10 pages prêt, débit moyen | 14,9 s | 15,7 s | 15,1 s | **12,1 s** |
| Document de 10 pages prêt, pointe : médiane, 95e, maximum | 82, 150, 939 s | 24,8, 49,5, 105 s | 130, 192, 208 s | **21,2, 40,3, 87,7 s** |
| Dépôts refusés (503), débit moyen, pointe | 0, 56 | 0, 0 | 0, 92 | **0, 0** |
| Prompts, débit moyen, pointe | 2,2, 11,1 s | 2,2, 13,3 s | 0,05, 0,10 s | **0,05, 0,14 s** |
| Réponses 502 (tout l'essai) | 19 | 14 | 0 | **0** |
| Pages par minute, pointe | 146 | 168 | 135 | **175** |
| `app` à la pointe : CPU moyen, mémoire maximale | 3,4, 1 671 Mio | 4,5, 2 091 Mio | 3,4, 1 678 Mio | **5,0, 2 081 Mio** |
| Analyseur, CPU | 0,19 | 0,23 | 0,20 | **0,28** |
| Pire cas mémoire (limite : 75 %) | 2 727 / 3 072 Mio | 5 092 / 6 144 Mio | 2 724 / 3 072 Mio (a) | **5 237 / 6 144 Mio** |

(a) Après un essai de charge, donc socle après usage compris, mais sans aperçus pendant les analyses. Avec aperçus, sur un conteneur neuf :
1 947 Mio. À 8 Go, les aperçus ont ajouté 145 à 258 Mio : le pire cas complet à 4 Go est donc **estimé** à environ 2 980 Mio, sous la
limite, avec peu de marge.

- **Générateur** : 0,07 CPU au plus ; il ne fausse pas la mesure. **Second analyseur** non essayé : 0,3 CPU au plus.
- **Rafale** : 150 documents d'une page envoyés ensemble, 150 acceptés.
- **Adresse commune** (50 sessions web) : avant, 9 générations refusées sur 20 au débit moyen ; après, aucun refus, pointe comprise.
- **Blocages** (`blocking_probe.py`, serveur réel, `/health` toutes les 5 ms) : aperçus d'un scan 480 ms avant, 4 ms après ; aucune autre
  étape au-delà de 22 ms (PDF dense de 100 pages, DOCX, CSV, termes).
- **EXT-98** (`keepalive_probe.sh`) : 27 réponses 502 sur 540 avec 5 s de maintien quand `app` se fige par moments, 0 avec 100 s.
- **Processus et fils d'`app`** : 236 au plus sur 256 (`pids`). La marge est faible : ne pas dépasser `MAX_PENDING_JOBS=150` sans la relever.

## Supposé ou extrapolé

- 20 et 100 agents : extrapolés des débits mesurés, comme le seuil du multi-VM ([étude](../../etude-multi-vm.md)).
- Une VM de l'établissement avec d'autres processeurs aura un autre débit par CPU : à revérifier avec `benchmarks/load/`.
- À 4 Go, `MAX_PENDING_MB=400` retient probablement la troisième analyse du pire cas ; le refus n'est pas journalisé.

## Constats et incidents

- **EXT-99** (ouvert, faible) : relire puis afficher un document de 100 pages peut dépasser la limite de débit par agent de l'extension.
- **Mots de passe de test affichés** : le début des mots de passe de `~/.obfusk8-test-accounts` a été affiché dans la session en listant
  les comptes. Rien dans le dépôt ni dans une commande envoyée. Secrets de laboratoire (D-049). Règle ajoutée aux deux `CLAUDE.md`.
- Le premier scénario du pire cas demandait ses aperçus trop tôt (404) : corrigé avant les mesures « après » retenues.

## Clôture

| Vérification | Résultat |
|---|---|
| `app/run-tests.sh` (suite complète, seccomp, sans réseau) | **1 383 réussis** ; les tests retouchés ensuite pour le typage, rejoués : 80 réussis |
| Tests des correctifs sans leur correctif | échouent bien : 7 (EXT-95, EXT-96), 3 (EXT-97, EXT-98) |
| ruff, mypy strict, bandit | ruff vert ; mypy : 4 remarques dans `test_analysis_queue.py`, antérieures au lot ; bandit : aucun constat nouveau |
| `e2e_document_flow`, `e2e_documents_api flow`, `e2e_auth_errors`, `e2e_text_api`, `e2e_extension_oidc tokens` | verts ; `exposed=0` partout, 34/34 pour l'API texte (les bancs web et API texte, lancés d'abord sans compte, n'avaient rien vérifié : relancés) |
| `check_no_content_in_logs.py`, `check_no_identifier_in_logs.py` | 0 valeur sur 633 ; 0 identifiant |
| `check_tokens_not_logged.py` sur les jetons des essais de charge | 0 trouvé **dans les journaux présents** |
| Extension, groupe lent compris (`SLOW=1`) | `check` 228 ; `browser` 104 ; `browser-firefox` 29 et 29 ; `e2e-lab-firefox` 3 et 3 ; `e2e-lab` 6/6 et fichiers finaux conformes, **après correction du banc** (EXT-E-29 : trop de Chromium en parallèle sur 8 cœurs) |

**Limite** : `app` et oauth2-proxy ont été recréés entre les essais ; les journaux de conteneur antérieurs sont perdus, donc non contrôlés.
Les journaux d'audit, conservés, l'ont été.

**Laboratoire** : 50 comptes de charge supprimés, fichiers de jetons effacés, `.env` inchangé, pile revenue à 2 CPU et 2 Go, avec l'image de
`fix/charge`. Le dossier vide `pyproject.toml/` vu à la racine du dépôt en début de lot n'y est plus ; cause non recherchée (vide, non suivi par git).

## À valider

1. D-097, dont la limite **ajoutée** par agent sur les aperçus web (120 par minute, 150 d'avance).
2. EXT-99 : garder la limite par agent, ou ne demander que les aperçus visibles dans l'extension.
3. Machine du pilote : 8 vCPU et 16 Go pour 50 agents.
