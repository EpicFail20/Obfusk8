# Crochets git du dépôt (D-088)

Les branches d'intégration (`protected-branches`) n'avancent que par `git merge --ff-only <lot>` ; aucun commit ne s'y fait.

- `pre-commit` et `pre-merge-commit` : refus immédiat d'un commit ou d'une fusion avec commit sur une branche protégée ;
- `reference-transaction` : refus de tout déplacement d'une branche protégée vers un commit qu'aucune autre branche (locale ou distante)
  ne contient ; couvre `cherry-pick`, `revert`, `rebase`, `am` et `commit --no-verify`, qui contournent `pre-commit`.

Installation, une fois par clone et après toute modification de ce dossier :

```
tools/git-hooks/install.sh
```

Le script copie les crochets dans `.git/hooks`. Pas de `core.hooksPath=tools/git-hooks` : ce chemin est lu dans l'arbre extrait, et une
branche qui n'a pas ces fichiers (branches d'intégration avant la fusion, branche ancienne) n'aurait plus aucun crochet.
