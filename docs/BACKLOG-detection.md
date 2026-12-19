# Backlog — amélioration continue de la détection

Document de travail (D-039) : la qualité de détection n'est plus un préalable aux phases suivantes. Chaque point indique l'état **mesuré**,
la piste proposée et un coût estimé ; **rien n'est implémenté ici**. Les décisions humaines déjà prises restent valables et sont citées.

Rappel de la doctrine (`CLAUDE.md` §0.1) : un faux négatif est plus grave qu'un faux positif. Toute piste est mesurée **avant et après** avec
le banc de qualité (`benchmarks/quality/`), le banc des secrets et le banc du flux documents, et ne doit jamais réduire le masquage pour gagner
en précision. La révision humaine obligatoire et l'avertissement à l'utilisateur couvrent les faux négatifs résiduels.

Coût : **S** (motif ou réglage, moins d'une journée, banc compris) · **M** (quelques jours, code et bancs) · **L** (changement d'approche,
nouvelle dépendance ou revalidation seccomp).

| # | Sujet | État mesuré | Piste proposée | Coût | Décision |
|---|---|---|---|---|---|
| 1 | **EXT-46 — noms tapés en minuscules** (style messagerie, surtout l'API texte) | **Résolu le 2026-12-18 pour l'API texte** : corpus dédié 305 → 515/552, tournures libres 112 → 159/192 ; corpus principal 0,973 → 0,982 sous chaque thème, puis 0,983 avec les mots de fonction hospitaliers (D-065) | Fait : indices de noms (liste de prénoms de l'INSEE, mots de contexte, mots de fonction hospitaliers comme indices jamais mis en capitale), `app/name_hints.py`. Reste : points 9 (prénom seul) et 10 (flux documents), noms sans indice ni prénom listé | M | D-064, D-065 |
| 2 | **EXT-18 — filtre PROPN** du correctif spaCy | Corpus principal : masquage 0,940 avec et sans filtre, 150 faux positifs avec contre 240 sans ; corpus complémentaire 1,000 dans les deux cas ; noms en minuscules : **5 noms perdus** par le filtre (15/36 contre 20/36) | Décision définitive après le point 1 (une mise en capitale rendrait le filtre neutre sur cette famille) ; mesurer sur le jeu indépendant (point 8) | S (mesure) | D-027 : conservé à titre provisoire |
| 3 | **EXT-32 — noms en contexte dense** (listes de garde, formulaires) | NER seul 44/64 noms des invites exposées ; NER + motif « titre ou fonction + Prénom Nom » 57/64, 0 correspondance hors nom sur 257 invites ; les 7 restants relèvent d'EXT-19 (noms anglais) | Reconnaisseur commun, liste hospitalière (Dr, Pr, Mme, M., IDE, AS, cadre, interne…), sondes ReDoS au plafond, faux positifs mesurés sur les documents de référence | S | D-032 |
| 4 | **EXT-41 — valeur coupée par un retour à la ligne dans un PDF** | 3 téléphones exposés en PDF, exactement les 3 coupés par un retour à la ligne ; 0 en DOCX et CSV | Pour l'analyse, joindre par une espace les sauts de ligne internes à un bloc PyMuPDF (positions conservées) ; test sur le PDF final (chaque morceau caviardé sur chaque ligne) ; risques : cellules de tableau jointes, « Jean-\nPierre » | M | D-029 |
| 5 | **EXT-42 — secrets dans les documents** | 6 SECRET exposés sur 6 dans le banc du flux documents (DOCX, CSV, PDF) ; par conception (D-015) les reconnaisseurs de secrets ne servent qu'à l'API texte | Les appliquer à tous les flux (référence unique, comme EXT-08/EXT-23), après mesure des faux positifs sur un corpus synthétique de documents ordinaires (code, configurations, comptes rendus) | M | D-028 |
| 6 | **EXT-40 — CSV à une seule colonne reconnue** | Non mesuré ; comportement documenté dans le code (deux en-têtes reconnus requis pour le masquage structurel) | Accepter un seul en-tête reconnu quand la ligne a la forme d'un en-tête (aucune valeur détectée), mesuré sur le banc CSV | S | À prendre |
| 7 | **Libellé lors d'un chevauchement** (décision 5 du 2026-10-05) | Précision par type CARD 0,28 : les chiffres espacés d'un NIR ou d'un IBAN sont aussi typés « carte » ; masquage correct | Ordre de priorité fixe et documenté (SECRET, NIR, IBAN, carte, téléphone…) dans `_merge_overlaps` ; la zone reste l'union des détections | S | D-031 |
| 8 | **Jeu de test indépendant** (`BENCH_CORPUS=holdout`) | Banc prêt (D-038) ; `~/obfusk8-holdout.jsonl` absent au 2026-12-18. Biais connu du corpus dédié d'EXT-46 : écrit par la même session que les règles | L'humain fournit des phrases écrites par lui au test manuel d'EXT-46 (synthétiques, jamais de vraies données) ; elles deviennent le jeu indépendant (hors dépôt), rejoué après chaque changement de détection ; seuls des chiffres agrégés sont rapportés | S (une fois le fichier fourni) | D-038, D-065 |
| 9 | **EXT-46 reste — prénom seul, sans indice** (minuscules ou majuscules) | Corpus dédié au 2026-12-18 : prénom seul en minuscules **52/60**, en majuscules **48/60** (8 et 12 exposés). Formes exposées : prénom en tête de phrase (« rose a appelé », « ANAÏS sera absent »), après une préposition qui n'est pas un indice (« chez margaux », « pour manon », « le dossier de LÉA », « de la part de ANAÏS »), en incise (« j'ai oublié, nathan je crois », « question pour toi, arthur, ») ; en majuscules, le NER lit souvent un mot isolé en capitales comme un sigle | Pistes à mesurer, chacune contre les pièges (111 mots, 17 touchés) : « chez », « pour », « de la part de » comme indices ; mise en casse de titre d'un prénom listé tout en majuscules (« MANON » → « Manon ») ; début de phrase seulement si le mot suivant est un verbe (« rose a appelé », mais « rose pâle »). Écarté le 2026-12-18 : le début de ligne comme indice (+11 noms, +8 pièges) | M | D-064, D-065 |
| 10 | **EXT-46 — indices de noms dans le flux documents** | Non mesuré : le flux documents n'a pas les indices (entrée de l'analyseur inchangée, vérifiée par test) | **Lot ultérieur**, après le lot de maintenance de sécurité : bancs documents (8 cas, fichiers finaux) avant et après, puis activation | M | D-065 (décision humaine du 2026-12-18) |
| 11 | **Images insérées des pages texte d'un PDF** (tampons, étiquettes patient, photos ; D-069 point 1) | Signalées à l'agent (« Images insérées non analysées »), jamais lues ; une page couverte à 50 % ou plus par des images est déjà lue entièrement par l'OCR | OCR de chaque image placée (rendu de sa zone à 300 dpi), zones gravées dans ses pixels ; ou page entière en traitement image dès qu'elle porte une image | M | **Bloquant pour le pilote** (D-045 point 28) |

## Points liés, hors détection proprement dite

- **Documents dans l'extension — analyse en arrière-plan avec suivi d'état** (D-068 point 3) : dépôt qui répond tout de suite, analyse
  suivie par l'extension, annulation possible pendant l'analyse. Aujourd'hui synchrone : un travail dont la page a été fermée pendant
  l'analyse reste jusqu'à `JOB_REVIEW_TTL_SECONDS` et occupe une place du quota.
- **Relèvement des seuils d'entrée des PDF** (D-070 point 2) : `MAX_PDF_ANALYSIS_CHARS` (45 000) et `PDF_OCR_PAGE_COST_CHARS` (4 500),
  soit 10 pages numérisées au plus, validés pour le prototype. Leur relèvement dépend de la limite de temps réellement appliquée
  (EXT-75, D-045 point 29, passe finale) et de l'analyse en arrière-plan ; à remesurer avec `e2e_documents_api.py long`.
- **Ajout d'un terme à masquer pendant la révision** (D-061, extension D-018 ; D-068 point 6) : hors de la phase « Documents dans
  l'extension », absent aussi de l'interface web.
- **D-030** (version de la normalisation dans l'empreinte `detection_config`) : traité en phase 2 bis, étape G.
- **EXT-19** (analyse toujours en français, noms anglais manqués) : changement de langue d'analyse, coût L (second modèle, mémoire de
  l'analyseur).
- **Latence** (D-033) : objectif absolu p95 < 100 ms sous 2 000 caractères ; chaque reconnaisseur ajouté par ce backlog est mesuré.
