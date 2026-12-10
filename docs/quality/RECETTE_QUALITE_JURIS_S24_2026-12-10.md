# Recette qualité juridique FPT sur le S24

## Révision et réglages en service

Exécuter depuis Debian sous Termux avec le backend et le superviseur en cours d’exécution.

```sh
curl -fsS http://127.0.0.1:18000/ready
```

Le mode backend complet renvoie `status: ready` et le SHA du processus qui traite les questions. Le statut `LOCAL_BRIDGE_READY` désigne la passerelle. Dans le terminal du superviseur, relever `UPDATE_APPLIED` et les dernières lignes `JURIS_QUALITY_SETTINGS`, `DIKEVIA_PISTE_CONFIGURATION` et `JURIS_CROSS_ENCODER_WARMUP` lorsqu’elles sont présentes. La première ligne énumère uniquement les états des réglages et la présence de la clé Groq. Le drapeau cross-encoder, le préchauffage et une trace `JURIS_CROSS_ENCODER status=completed` ou `status=reused_early_scores` correspondent à trois vérifications différentes.

| Réglage effectif | Effet attendu quand il est actif |
|---|---|
| `conversational` | Assemblage conversationnel à partir de propositions et étapes contrôlées |
| `reasoning`, `structured_facts` | Raisonnement rattaché à ses prémisses et extraction bornée d’indices factuels déclarés |
| `structured_documentary`, `completeness` | Passages documentaires versionnés, points non traités explicites, prochaines étapes de vérification |
| `corpus_crosscheck`, `source_dedup` | Recherche comparative déjà prévue et déduplication des versions identiques |
| `vector`, `cross_encoder`, `cross_encoder_early` | Recherche vectorielle et reclassement local avec réutilisation des scores précoces |
| `groq_public_trial`, `groq_configured`, `capacity_failover` | Pilote limité au fondateur et aux questions publiques FPT admissibles. Les pièces, l’historique personnel et le BIP privé restent dans leur périmètre. |

Conserver pour chaque passage la date, le SHA, ces réglages, l’empreinte du corpus si disponible et la configuration des modèles. Les deux états de la recette doivent différer uniquement par le correctif ou le drapeau étudié. Si la révision change pendant une collecte, le collecteur s’arrête au premier écart constaté.

## Collecte indépendante et revue

Le jeu réservé existant contient 100 cas synthétiques dans dix familles. Les questions restent identiques. La difficulté est répartie en trois niveaux avant exécution. Le premier porte sur l’identification du cadre utile, le deuxième sur l’application conditionnelle, le troisième sur la confrontation de régimes, de pièces ou de périodes. Ce classement décrit la charge de raisonnement attendue. Les références et les réponses de référence doivent encore être revues par un référent FPT.

Sur le téléphone, depuis le checkout `main` comportant le collecteur compatible avec l’adresse locale, lancer d’abord un lot de cinq. Le collecteur utilise une session de test Auth0 autorisée déjà fournie localement par les variables `DIKEVIA_BENCHMARK_ACCESS_TOKEN`, `DIKEVIA_BENCHMARK_ID_TOKEN` et `DIKEVIA_BENCHMARK_ORGANIZATION_ID`. L’exécution continue seulement si la révision déclarée par `/ready` et par chaque réponse correspond au SHA attendu. Choisir un fichier différent pour chaque réglage testé. Les exports et les jetons restent hors du dépôt.

```sh
umask 077
mkdir -p "$HOME/.dikevia/recette"
REVISION=$(curl -fsS http://127.0.0.1:18000/ready | python3 -c 'import json,sys; print(json.load(sys.stdin)["revision"])')
DATASET="$HOME/.dikevia/recette/juris_holdout_v1.json"
git show "HEAD:docs/quality/juris_holdout_v1.json" > "$DATASET"
RESULTATS="$HOME/.dikevia/recette/${REVISION}-reference.jsonl"
python3 scripts/run_authenticated_fpt_benchmark.py --api http://127.0.0.1:18000 \
  --expected-revision "$REVISION" --dataset "$DATASET" --out "$RESULTATS" \
  --max-requests 5 --delay-seconds 2
```

Reprendre avec le même fichier pour compléter le jeu si le quota disponible le permet. Le collecteur remonte les échéances dépassées et les latences P50/P95 des réponses obtenues. Il interrompt le lot sur une erreur inattendue ou un refus HTTP lié à l’authentification ou au quota. Pour mesurer la recherche hybride, utiliser le parcours avec embeddings de la recette existante et relever le mode de recherche effectif. Un client sans embedding peut produire un échantillon lexical.

```sh
REVUE="$HOME/.dikevia/recette/${REVISION}-revue.json"
python3 scripts/fpt_benchmark.py prepare-review --dataset "$DATASET" \
  --responses "$RESULTATS" --out "$REVUE"
python3 scripts/fpt_benchmark.py score --dataset "$DATASET" \
  --responses "$RESULTATS" --reviews "$REVUE" --out "${REVUE%.json}-scores.json"
```

Le score s’exécute après notation humaine. Faire revoir les versions en aveugle avec la même grille, puis comparer les résultats par cas et par difficulté. Pour chaque réponse, examiner l’exactitude, les éléments demandés et traités, les références et leur applicabilité, la justification d’une abstention et la prochaine étape proposée. Comparer les classements sur les mêmes jugements de pertinence indépendants avec `scripts/audit_staging_vector_retrieval.py`. Le temps syndical se mesure à livrable accepté via le protocole de l’espace syndical.

## Diagnostic des réponses documentaires

Pour une question fictive, joindre les lignes `JURIS_TURN_DURATION`, `JURIS_LITERAL_DOCUMENTARY_ANSWER`, `JURIS_CLAIM_VALIDATION`, `JURIS_CLAIM_ENTAILMENT` et `JURIS_GROQ_SCOPE` par `request_id`. La restitution littérale peut avoir une cause initiale propre, indiquée par `original_reason`. Relever les événements `AI_PROVIDER_*` adjacents lors d’un essai séquentiel. Les traces visées contiennent des codes techniques, des compteurs et des durées. Communiquer ces lignes uniquement pour des essais fictifs.

- Catalogue fournisseur transitoirement inaccessible ou inférence bloquée. Distinguer quota, timeout et panne de capacité.
- Sources candidates sans preuve admissible. Vérifier la période, le versant, le statut de l’agent et les motifs d’exclusion.
- Propositions absentes ou rejetées. Vérifier les passages exacts, la couverture des sous-questions et les verdicts du contrôle contradictoire.

Les essais de panne simulée Cloud valident la bascule technique et les réserves du mode documentaire. La comparaison de qualité, la latence native et le temps gagné nécessitent des réponses du S24 et une relecture humaine.

## Rejeu ciblé après les essais sur l’appareil

La révision `15174bbe` a répondu en **69,5 s** à une définition de l’IFSE et en **40 s** à un cas de remplacement prolongé sans dépassement déclaré des horaires. La première réponse a mêlé des règles de l’État et le cadre territorial malgré quatre propositions retenues. La seconde a surtout traité les heures supplémentaires et la prescription. Deux axes disposaient de documents admissibles sans proposition retenue. Ces essais se sont déroulés en réseau 5G faible.

Comparer dans les mêmes conditions avant de changer d’autres réglages. Pour l’IFSE, relever séparément la définition de l’IFSE, la distinction avec le CIA et le fondement de l’application territoriale. Pour un remplacement, vérifier les démarches de réexamen du régime indemnitaire, les conditions d’examen de la NBI et l’attribution correcte de la négation à l’agent. Vérifier l’existence d’une règle ou d’un acte applicable avant de qualifier un droit individuel.

Sur une définition nationale ouverte avec un contexte neutre, observer `AI_PROVIDER_ROUTE`, `AI_GROQ_REQUEST_TOO_LARGE` et le fournisseur qui termine la synthèse. Si `no_local_documents` figure dans `JURIS_GROQ_SCOPE`, le champ `local_blockers` précise si l’exclusion tient à la collectivité sélectionnée, aux pièces sélectionnées, au consentement ou à l’autorisation d’utiliser des documents locaux. La décision d’envoi conserve les mêmes conditions de confidentialité.


## Référence comparative et restauration sélective

Les deux rejeux de `4828e9c6` sur S24 ont donné 45,098 s et 33,314 s ; respectivement 2/4 et 0/1 propositions ont franchi les contrôles finaux, contre 4/4 et 2/3 pour `15174bbe`. Ces petits échantillons ne démontrent ni une causalité ni une supériorité juridique globale. Le contrôle FPT/FPE plus strict est conservé.

La référence comparative reste `15174bbe`. Le nouveau réglage `JURIS_INDEMNITY_RESEARCH_TRIAL_ENABLED=false` isole uniquement l'expérience de planification indemnitaire du dernier commit (axes IFSE/CIA imposés, planification des missions supplémentaires et exclusions thématiques associées). Les améliorations générales de qualification des litiges personnels, les observations factuelles, la synthèse compacte Groq, le diagnostic de routage, la liaison aux preuves transmises et les contrôles d'applicabilité demeurent actifs selon leurs réglages existants. Aucun retour global de branche ni affaiblissement du contrôle des citations, de la temporalité, de la confidentialité ou des habilitations.

La voie de référence conserve des limites : elle peut encore surreprésenter les IHTS et la prescription ; les améliorations expérimentales restent disponibles pour une comparaison contrôlée. Ne pas réactiver cette expérience avant un benchmark indépendant par axes et passages probants. Ne pas confondre résultat CI et validation juridique en conditions réelles. Comparer les modes avec les mêmes paramètres, le même corpus, les mêmes questions et les mêmes conditions fournisseur/réseau ; conserver les erreurs observées, sans ajouter de règles spécifiques aux questions.
