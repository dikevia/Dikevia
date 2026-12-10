# Recette de l’espace de travail syndical FPT — 10 décembre 2026

Le parcours prioritaire du 15 décembre part d’une question d’un agent territorial. Le représentant retrouve le passage cité, confronte les pièces, révise sa stratégie, reprend l’échange et emporte son projet annotable. Le représentant choisit le moyen, le destinataire et la suite à donner.

## Maturité et utilité syndicale

| Priorité démo | Travail du représentant | Ce qui existe dans le produit | Ce qui demande encore une vérification métier ou sur appareil |
|---|---|---|---|
| P0 | Rechercher et expliquer le droit | Recherche sur corpus et compléments PISTE, références aux textes et décisions, assemblage conversationnel sous drapeau, réponse documentaire en cas d’indisponibilité. Les guides privés ont un usage documentaire restreint. | Revue humaine des sources, des réserves et des réponses libres. Recall@k, MRR et nDCG sur des jugements de pertinence indépendants. |
| P0 | Constituer et reprendre un dossier individuel | Dossier privé par conversation, propriétaire et organisation, édition, protection contre les révisions périmées, actualisation explicite des échanges et conservation des notes. | Essai sur le S24 avec la configuration de la démonstration. Un historique incompatible ou un dossier clôturé bloque l’actualisation. |
| P0 | Confronter les pièces et dater les faits | Chronologie des dates et périodes déclarées, inventaire des citations, références de pièces et fiche de comparaison entre deux passages avec leurs dates et pages. | Le représentant examine les originaux, attribue chaque déclaration et tranche les contradictions. L’extraction automatique des événements de toutes les pièces reste partielle. |
| P0 | Préparer la défense contradictoire | Fiche de travail pour procédure, droit, matérialité et proportionnalité. Renvois aux moyens, objections et réponses indexés dans les analyses quand ils existent. Relance sur les décisions favorables et défavorables. | Apprécier les analogies de fait, les éléments défavorables, les conditions d’application et le poids des preuves. |
| P0 | Produire et conserver un écrit | Gabarits de demande de rédaction, brouillon modifiable par le représentant, fiches et historique exportables en PDF. Export OpenDocument éditable via le web et l’API. | Relire les conclusions, pièces, destinataires et notifications avant toute utilisation. Recette de l’ensemble du parcours avec un représentant. |
| P1 | Préparer CST, CAP, CCP et F3SCT | Accès existants, préparation selon l’instance, recherche documentaire, dossiers de séance, questions, pièces, compte rendu et actions. | Vérifier un ordre du jour inédit par instance. Relire la compétence, le stade et les formalités pour la situation et la date retenues. |
| P1 | Suivre les pièces, les démarches et les échéances | Points à vérifier, plan d’action éditable, actions de séance, relance sur la procédure et les dates de notification. | Renseigner les responsables et les dates certaines. L’alerte automatique sur les échéances d’un dossier individuel reste à développer. |

Le backend du S24 à la révision `fe231641` et le fonctionnement du superviseur ont été confirmés par le fondateur. Le code des fiches et leur actualisation sont présents dans cette révision. `JURIS_UNION_DOSSIER_WORKSPACE_ENABLED` et `JURIS_CONVERSATIONAL_ANSWER_ENABLED` valent `false` par défaut. L’état réel de ces réglages sur le téléphone dépend de sa configuration locale. La nouvelle actualisation via la passerelle et l’export ODT arrivent avec `4a66d8d3`. L’API du dossier expose `union_workspace_enabled` à son propriétaire. Le bouton d’actualisation concerne les dossiers ouverts. Les deux exports reprennent les notes enregistrées et les réserves de vérification. La copie ODT peut ensuite être modifiée dans un traitement de texte indépendamment du dossier enregistré.

## Essai chronométré à qualité comparable

Préparer deux cas fictifs de difficulté comparable par tâche, avec les mêmes informations disponibles, le même résultat attendu et un critère d’acceptation écrit. Alterner l’ordre « pratique habituelle / Dikévia » entre les essais. Chronométrer du début de lecture à la livraison du document, y compris les recherches infructueuses, la relecture, les corrections et l’export. Un second lecteur évalue les livrables avec la même grille.

| Parcours | Situation fictive inédite proposée | Livrable permettant d’arrêter le chronomètre |
|---|---|---|
| DEFENSE | Une convocation et un compte rendu donnent deux dates différentes. L’agent conteste un propos attribué par un tiers. | Chronologie attribuée, confrontation de deux passages, argument, objection, pièce à demander et réserve sur le délai. |
| COURRIER | Après un premier entretien, une précision arrive sur la remise d’un compte rendu. | Projet annotable rouvert dans un traitement de texte avec la nouvelle déclaration, les réserves et les références conservées. |
| CST ou F3SCT | Deux versions d’une note sur une réorganisation décrivent différemment les horaires et les risques. | Dossier de séance daté avec pièces distinctes, compétence à vérifier, questions et action de suivi. |
| CAP ou CCP | La situation individuelle soumise au représentant comporte une ambiguïté sur le statut de l’agent. | Qualification conditionnelle de l’instance, pièces à demander et procédure à vérifier avant de conclure. |

Le relevé local accepte cet en-tête CSV et une ligne par paire. `essai` est un numéro propre au parcours. Les durées sont des secondes entières positives. Saisir uniquement les codes de parcours et les deux verdicts parmi `ACCEPTE`, `A_REVOIR` et `INACHEVE`. Conserver les relevés hors du dépôt.

```csv
parcours,essai,secondes_habituelles,secondes_dikevia,qualite_habituelle,qualite_dikevia
```

```sh
python scripts/mesurer_temps_syndical.py /chemin/prive/releves.csv
```

Le bilan publie les effectifs et les secondes consommées sur tous les essais. Il calcule la différence signée, la médiane des différences par paire et le pourcentage du temps habituel sur les paires dont les deux livrables sont acceptés. Une perte de temps apparaît avec un signe négatif. En l’absence de paire comparable, l’estimation reste vide.

## Mesures disponibles pour cette livraison

Sur une machine de développement, le dossier synthétique de 24 messages et 12 versions conserve les 12 versions et le statut conditionnel avant et après le complément d’export. Sur 1 000 assemblages en mode fiches, les P50/P95 passent de 0,110/0,209 ms sur `fe231641` à 0,105/0,155 ms sur `4a66d8d3`. Ces valeurs dépendent de la charge locale. Sur un deuxième cas de 24 messages, 50 exports après chauffe donnent une P50/P95 de 1,31/1,66 ms pour l’ODT et de 33,73/46,38 ms pour le PDF. LibreOffice a ouvert l’ODT synthétique et l’a exporté en PDF avec le brouillon, les accents et le statut attendus.

L’audit du jeu de 100 questions recense 310 références candidates. Le contrôle de préparation sans export de réponses ni revues humaines indique zéro réponse collectée et zéro revue dans ce relevé. La latence de la conversation sur S24, le taux d’abstention réel, l’exactitude juridique et les minutes gagnées par les représentants restent à mesurer sur le candidat.
