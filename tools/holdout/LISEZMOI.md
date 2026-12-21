# Jeu de test indépendant (D-038) : conversion

Le jeu indépendant sert **uniquement à la mesure finale** de la détection, une fois les règles fixées. Il reste **hors du dépôt**
(`~/obfusk8-holdout.jsonl`, mode 600) et personne d'autre que vous ne l'ouvre.

Phrases admises : cas **reconstitués** uniquement, inventés à partir du type de manque signalé ; jamais un cas réel, même anonymisé (D-084 point 6).

1. Écrire un fichier texte, une phrase par ligne, chaque valeur à masquer entre crochets, son type après une barre s'il ne s'agit pas
   d'un nom de personne :

   ```
   [xavier] est en train de rappeler le [06 12 34 56 78|PHONE].
   Rendez-vous avec [Mme Lefèvre] à [Rennes|LOCATION] le [3 mars|DATE].
   ```

   Types : `PERSON` (par défaut), `LOCATION`, `ADDRESS`, `PHONE`, `EMAIL`, `DATE`, `IBAN`, `NIR`, `CARD`, `PATIENT_ID`, `SECRET`.
   Lignes vides et lignes commençant par `#` ignorées ; un crochet qui n'est pas une valeur s'écrit `\[` ou `\]`.
2. Convertir (le script n'affiche que le nombre de phrases et de valeurs, jamais le contenu ; une ligne invalide est signalée par son
   numéro) :

   ```sh
   python3 -I tools/holdout/convert.py ~/mes-phrases.txt            # écrit ~/obfusk8-holdout.jsonl
   python3 -I tools/holdout/convert.py ~/mes-phrases.txt --replace  # remplace un jeu existant
   ```

3. Garder le fichier source hors du dépôt, ou le supprimer. **Moins de 30 phrases : la mesure n'est pas probante.**

Mesure : `BENCH_CORPUS=holdout` (`benchmarks/quality/run_quality_bench.py`), chiffres agrégés seulement.
