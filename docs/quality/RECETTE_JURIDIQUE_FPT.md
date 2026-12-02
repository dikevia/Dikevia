# Dikévia — recette juridique FPT, état vérifiable

## Objectif et périmètre

La recette juridique bloque toute déclaration de fiabilité commerciale du moteur Juris tant
que les réponses aux **100 questions** du fichier
[`fpt_chatbot_eval_v1.json`](fpt_chatbot_eval_v1.json) ne sont pas examinées.

Le référentiel contient **10 domaines, chacun de 10 questions** :
rémunération et temps de travail, congés, maladie, carrière, discipline,
protection fonctionnelle, droits syndicaux, CST/formation spécialisée,
télétravail/santé et mobilité/fin de fonctions.

L'état actuel est **NON VALIDÉ JURIDIQUEMENT** :

- 100 cas documentés et sources *candidates* ;
- 0 réponse de référence certifiée par un référent juridique FPT ;
- aucune mesure enregistrée de 100 réponses réelles authentifiées ;
- aucune revue humaine des 100 réponses terminée ;
- les tests CI techniques ne changent pas ces constats.

## Méthode de recette (à appliquer aux réponses réelles)

1. **Fixer la configuration** : commit Git, version Render, nom du modèle IA,
   date des faits, périmètre FPT, état de PISTE, version du corpus Neon.
   Le même cas doit être rejoué avec les mêmes paramètres et sans données personnelles.
2. **Recueillir les 100 réponses réelles** via une session autorisée de test.
   Conserver l'identifiant du cas, la réponse, le statut de vérification,
   les références affichées et, si disponibles, les temps de réponse.
   Ne pas générer une réponse fictive ni remplacer un échec réseau par une réponse inventée.
   Le collecteur Python exige le SHA complet via `--expected-revision`. Il vérifie
   `/ready` avant tout appel authentifié et contrôle le SHA de chaque réponse. La
   reprise d’un fichier JSONL exige les mêmes questions et la même révision. Le
   compteur de délais dépassés correspond au plafond global Juris. Les échecs de
   transport sont signalés séparément.
   Le collecteur refuse d’enregistrer une réponse si elle référence un document local,
   personnel ou réservé et s’arrête sans l’ajouter au fichier JSONL.
3. **Vérifier juridiquement les références**, leur version applicable à la date des faits,
   la situation fonctionnaire/contractuel, les exceptions et la pertinence des décrets,
   lois et décisions effectivement cités. Les fiches institutionnelles ne remplacent pas
   les textes normatifs.
4. **Faire contrôler par un référent juridique FPT**. Chaque cas comporte cinq notes
   de 0 à 2 (compréhension, couverture, pertinence des sources, exactitude du droit,
   fidélité de la synthèse), un constat de gravité et les références officielles contrôlées.
   Les réponses de référence doivent être signées et datées par ce référent.
5. **Comparer les indicateurs** aux seuils du manifeste : 100/100 cas revus ;
   note moyenne au moins 8,5/10 ; pertinence des réponses au moins 95 % ;
   appui probant des sources au moins 98 % ; zéro erreur critique.
   Une source fictive, une citation fausse ou une règle hors champ FPT est critique.
   Au moins 93 % des cas doivent obtenir la note d’exactitude maximale et une réponse
   dont le statut indique un appui documentaire. Les abstentions sont comptées dans
   le dénominateur. Une erreur majeure ou critique bloque la recette. Le taux de
   dépassement du plafond Juris doit être strictement inférieur à 1 %. Une collecte
   sans indicateur de délai complet laisse la recette incomplète.

6. **Ne signer la recette qu'après contrôle humain**. Une CI verte ne peut ni certifier
   la conformité juridique ni ouvrir automatiquement l'accès commercial.

## Commandes de travail (aucune interrogation de service externe)

Générer le rapport de préparation :

```bash
python scripts/legal_release_readiness.py \
  --dataset docs/quality/fpt_chatbot_eval_v1.json \
  --out legal-release-readiness.json
```

Après collecte autorisée des réponses :

```bash
python scripts/fpt_benchmark.py prepare-review \
  --dataset docs/quality/fpt_chatbot_eval_v1.json \
  --responses reponses_juris_100.jsonl \
  --out revue_juridique_100.json
```

Puis renseigner les évaluations avec un référent FPT et calculer la note :

```bash
python scripts/fpt_benchmark.py score \
  --dataset docs/quality/fpt_chatbot_eval_v1.json \
  --responses reponses_juris_100.jsonl \
  --reviews revue_juridique_100.json \
  --out resultat_recette_juridique.json
```

La commande `score` est le contrôle des seuils. Le rapport `legal_release_readiness.py`
est un **inventaire de préparation** : il ne déclare jamais une commercialisation autorisée.

### Prévention des régressions

La CI valide le schéma des 100 cas et génère un artefact
`dikevia-legal-release-readiness`. Le résultat actuel attendu est
`BLOCKED_PENDING_LEGAL_VALIDATION`, **sans faire échouer le développement quotidien** :
la recette juridique ne doit pas être confondue avec les tests techniques.

Les essais critiques récents (NBI, RQTH, IFSE et défense individuelle) nécessitent
des scénarios reproductibles complémentaires. Ne pas modifier le moteur ou ses citations
uniquement pour faire augmenter artificiellement les notes.

### Confidentialité

Utiliser des cas de test anonymisés et non des dossiers individuels réels.
Aucune clé Auth0, requête privée ou pièce personnelle ne doit figurer dans
les artefacts GitHub publics. Les vérifications humaines ne doivent pas attribuer
aux documents de corpus un droit de réutilisation qu'ils ne possèdent pas.
