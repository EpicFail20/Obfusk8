# Crochets git du dépôt (D-088)

Les branches d'intégration (`protected-branches`) n'avancent que par `git merge --ff-only <lot>` ; aucun commit ne s'y fait.

- `pre-commit` et `pre-merge-commit` : refus immédiat d'un commit ou d'une fusion avec commit sur une branche protégée ;
- `reference-transaction` : refus de tout déplacement d'une branche protégée vers un commit qu'aucune autre branche (locale ou distante)
  ne contient ; couvre `cherry-pick`, `revert`, `rebase`, `am` et `commit --no-verify`, qui contournent `pre-commit`.

Installation, une fois par clone (la configuration git n'est pas versionnée) :

```
git config core.hooksPath tools/git-hooks
```

Vérification : `git config --get core.hooksPath` doit répondre `tools/git-hooks`.
