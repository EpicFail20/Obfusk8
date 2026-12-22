# Archives de la documentation

Documents qui ne servent plus au quotidien, gardés **tels qu'ils ont été écrits** (déplacés par `git mv` le 2026-12-22, D-090 :
`git log --follow <fichier>` retrouve leur historique). Seuls les liens relatifs devenus faux après le déplacement ont été corrigés.
Ce qui est en vigueur est dans [`../architecture.md`](../architecture.md), [`../DECISIONS.md`](../DECISIONS.md) et
[`../FINDINGS.md`](../FINDINGS.md) ; le résumé des phases dans [`../historique.md`](../historique.md).

## Registres complets

| Fichier | Contenu |
|---|---|
| [`DECISIONS-detail.md`](DECISIONS-detail.md) | Texte complet des décisions D-001 à D-089 (contexte, alternatives écartées, conséquences), dont le texte d'origine de D-045 |
| [`FINDINGS-detail.md`](FINDINGS-detail.md) | Texte complet des constats EXT-01 à EXT-88, avec preuves et historique de correction ; les constats résolus après le 2026-12-22 y sont ajoutés à la fin |

## Comptes rendus de phase (`comptes-rendus/`)

Les comptes rendus nouveaux sont écrits directement ici, avec une ligne dans [`../historique.md`](../historique.md).

| Fichier | Phase | Date |
|---|---|---|
| [`phase-1-prompt.md`](comptes-rendus/phase-1-prompt.md) | Prompt de la phase 1 (API texte) | 2026-10-02 |
| [`phase-1-report.md`](comptes-rendus/phase-1-report.md) | Phase 1 : socle serveur de l'extension | 2026-10-02 |
| [`phase-2-report.md`](comptes-rendus/phase-2-report.md) | Phase 2 : serveur prêt pour un pilote | 2026-10-04 |
| [`phase-2-bis-report.md`](comptes-rendus/phase-2-bis-report.md) | Phase 2 bis : durcissement | 2026-10-05 |
| [`phase-2-ter-dependances.md`](comptes-rendus/phase-2-ter-dependances.md) | Phase 2 ter : inventaire des dépendances (étape A) | 2026-10-06 |
| [`phase-2-ter-report.md`](comptes-rendus/phase-2-ter-report.md) | Phase 2 ter : mise à jour des dépendances | 2026-10-06 |
| [`phase-disponibilite-report.md`](comptes-rendus/phase-disponibilite-report.md) | Disponibilité et Keycloak de laboratoire | 2026-10-07 |
| [`phase-python-report.md`](comptes-rendus/phase-python-report.md) | Analyseur sur notre base, Python 3.14 | 2026-10-07 |
| [`phase-3-report.md`](comptes-rendus/phase-3-report.md) | Phase 3 : prototype de l'extension (serveur) | 2026-10-07 |
| [`phase-option2-report.md`](comptes-rendus/phase-option2-report.md) | Option 2 : jeton OIDC de l'extension (serveur) | 2026-10-12 |
| [`phase-ext46-report.md`](comptes-rendus/phase-ext46-report.md) | EXT-46 et nouveau travail (serveur) | 2026-12-18 |
| [`phase-maintenance-report.md`](comptes-rendus/phase-maintenance-report.md) | Maintenance de sécurité | 2026-12-18 |
| [`phase-documents-report.md`](comptes-rendus/phase-documents-report.md) | Documents dans l'extension (serveur) | 2026-12-18 / 19 |
| [`retours-2026-12-19-report.md`](comptes-rendus/retours-2026-12-19-report.md) | Retours du test manuel du mode forcé | 2026-12-19 |
| [`passe-finale-report.md`](comptes-rendus/passe-finale-report.md) | Passe finale du prototype (lots 1 à 7) | 2026-12-20 / 22 |

## Traductions anglaises de documents internes (`traductions/`)

Depuis D-090, les documents internes sont en français seulement ; ces traductions ne sont plus tenues à jour.

| Fichier | Original en vigueur |
|---|---|
| [`dependency-maintenance.md`](traductions/dependency-maintenance.md) | [`../maintenance-dependances.md`](../maintenance-dependances.md) |
| [`translating-the-interface.md`](traductions/translating-the-interface.md) | [`../traduire-interface.md`](../traduire-interface.md) |
| [`benchmarks-README.en.md`](traductions/benchmarks-README.en.md) | [`../../benchmarks/README.md`](../../benchmarks/README.md) |
