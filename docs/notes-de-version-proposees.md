# Proposition de version (aucune étiquette créée, rien de publié)

- **Serveur : `0.2.0-rc.1`**, puis `0.2.0` après le pentest. Dernière étiquette : `v0.1.0`.
- **Extension : `0.2.0`** (aujourd'hui `0.1.0`), première version compatible avec ce serveur.

Raison : fonctions nouvelles et changements visibles depuis `0.1.0`, mais ni pilote ni pentest ; `1.0.0` serait prématuré.

## Notes de version du serveur

**Nouveau**
- API pour l'extension de navigateur : texte, documents, événements de sécurité ; jeton OIDC propre, client et origine vérifiés.
- Pages numérisées et photos lues par OCR ; images insérées dans les pages de texte analysées.
- Analyse des documents en arrière-plan, annulable, arrêtée à une limite de temps réelle.
- Graphiques et SmartArt des DOCX retirés, sauf si l'agent choisit de les garder.
- Journal des événements de sécurité, désactivé par défaut.

**Corrigé (sécurité)**
- **La valeur masquée d'un champ de formulaire PDF restait dans le fichier final.** Un fichier produit par une version antérieure à
  partir d'un formulaire est à considérer comme non anonymisé.
- DOCX : en-têtes de première page, zones de texte et contrôles de contenu désormais analysés ; données invisibles retirées.
- Dépendances à jour au 2026-12-21.

**Changements visibles**
- Dans le fichier final, champs, liens et signets deviennent du texte simple ou disparaissent ; une page PDF qui cachait du contenu devient
  une image, sans texte sélectionnable.
- L'envoi d'un document affiche une page d'attente ; l'API répond 202, puis l'état.

**À la mise à jour** : `EXTENSION_ALLOWED_AZP` obligatoire dès que le jeton est exigé.

## Notes de version de l'extension

- Connexion OIDC, espace de travail, onglet Documents, mode forcé (guidé, averti, forcé), Firefox ESR.
- Effacement au verrouillage et à l'inactivité ; contournements signalés au serveur.
- Graphiques et SmartArt d'un DOCX : choix de l'agent, confirmation si une donnée y est détectée.
