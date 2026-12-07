# Réutilisation des outils juridiques ouverts — Dikévia

## Périmètre et provenance

Les méthodes ci-dessous sont réimplémentées dans les composants Dikévia existants ; aucun dépôt externe, poids de modèle, SDK payant ni règle juridique étrangère n'est incorporé. Les références ne constituent pas une validation des performances ni une garantie de gratuité d'un service hébergé.

| Référence publique | Méthode étudiée | Décision |
|---|---|---|
| [Claude for Legal — chronology](https://github.com/anthropics/claude-for-legal/tree/main/litigation-legal/skills/chronology) | Date et provenance de chaque entrée, lacunes, relecture | Première adaptation : chronologie des déclarations ; pas d'extraction automatique d'événements |
| [Claude for Legal — claim-chart](https://github.com/anthropics/claude-for-legal/tree/main/litigation-legal/skills/claim-chart) | Relier les éléments d'une argumentation à leurs preuves et détecter les lacunes | Première adaptation : inventaire des marqueurs de référence par réponse ; matrice de moyens de droit à construire sur des règles FPT validées |
| [LawDroid legal-aid](https://github.com/lawdroidAI/legal-aid-plugin) | Qualification initiale, suivi, passage à un intervenant, relecture | Réutiliser les dossiers, les sessions d'instance et les contrôles d'accès existants ; aucune règle d'éligibilité américaine |
| [LibreJustice](https://github.com/librejustice/librejustice) | Relations décisions–dispositions et version des articles à la date pertinente | Étendre les relations déjà présentes dans le graphe Dikévia après mesure ; pas de copie du corpus ni d'appel à son API bêta à ce stade |
| [OpenContracts — PDF data layer](https://github.com/Open-Source-Legal/OpenContracts/blob/main/docs/architecture/PDF-data-layer.md) | Positions dans les pages, annotations, hiérarchie des documents | Expérience locale à partir des passages déjà extraits ; pas de pile Docker complète |
| [LQ.AI — document pipeline](https://github.com/LegalQuants/lq-ai/blob/main/docs/adr/0006-document-pipeline-architecture.md) | Ancrages exacts dans un flux de texte, provenance, contrôles déterministes | Réutiliser les contrôles de citations existants, mesurer les offsets sur des extraits littéraux ; ne pas importer PyMuPDF/Docling/Redis |
| [Docassemble](https://github.com/jhpyle/docassemble) | Entretiens conditionnels et assemblage documentaire | Réutiliser les fiches et les formulaires existants |
| [LegalBench-RAG](https://github.com/ZeroEntropy-AI/legalbenchrag) | Mesure indépendante de la récupération de passages | Adapter les mesures à la FPT avec jugements humains, sans importer de données hors domaine |

Avant toute reprise littérale de code, contrôler la licence de la version figée, des dépendances et des données, puis conserver les mentions requises.

## Livraison initiale

- `backend/app/dossiers.py` : option de chronologie distinguant la date déclarée des faits de la date d'échange et registre de relecture, uniquement à partir des messages déjà chargés par le chemin propriétaire/organisation.
- `JURIS_STRUCTURED_DOSSIER_REVIEW_ENABLED=false` : valeur par défaut ; aucune activation d'environnement.
- Le registre indique la correspondance des marqueurs de citation avec les métadonnées de la réponse concernée. Il ne valide ni le contenu d'une référence, ni la pertinence d'une règle, ni les faits. Un marqueur manquant ou ambigu reste signalé.
- Les limites de taille des champs existants sont conservées. Les dossiers existants ne sont pas réécrits. L'édition manuelle des champs reste possible et n'est pas une validation.
- Pas de migration, nouvelle route, nouvelle dépendance ni transfert de pièces. Tests synthétiques dans `test_v328_legal_dossiers.py`.

## S24 : deux expériences locales, pas deux plateformes complètes

Réutiliser le runtime téléphonique Dikévia et son périmètre d'accès. Exécuter séquentiellement, au premier plan, sans root ni exposition de port au réseau ; pas d'installation des stacks OpenContracts, LQ.AI ou LibreJustice. Le runtime local est une expérimentation pour le fondateur, non un service disponible pour d'autres agents.

1. Analyse des passages d'une pièce : texte déjà extrait, positions de caractères vérifiables, pages si connues ; aucune OCR lourde ni nouvelle transmission de document privé.
2. Contrôle du registre : rapprochement exact des passages et des références, détection des incohérences ; aucune certification automatique.

Commencer par des données publiques/synthétiques. Mesurer RAM disponible, pic RSS du processus, temps, température et batterie, en comparant au même parcours sans module. Ne pas lancer deux charges en parallèle ; interrompre en cas de pression mémoire, chauffe ou fermeture Android. Les seuils de mémoire doivent être mesurés sur le téléphone, pas déduits de la RAM au repos. Aucune compatibilité ni accélération Android n'est acquise sans recette.

## Étapes suivantes

- Contrôler la CI et le parcours dossier de bout en bout, y compris le PDF et l'accès propriétaire.
- Inventorier les types de preuve déjà disponibles ; conserver les pièces privées dans leur périmètre autorisé.
- Développer une matrice faits / éléments à établir / références / arguments / objections / lacunes en réutilisant les mécanismes FPT existants ; aucune règle inventée, aucune date de recours calculée sans base juridique applicable et faits suffisants.
- Pour chaque module, comparer avec le comportement initial sur des cas figés ; un score de récupération ne remplace pas la notation juridique humaine.
- Ne pas déployer, changer le corpus ni activer un drapeau avant décision explicite et preuve de non-régression.
