# Mesure de parité des embeddings navigateur / FastEmbed

## Objet

Ce protocole compare, sur les mêmes textes, les vecteurs générés par le worker navigateur Transformers.js et par FastEmbed côté Python. Il ne contacte aucune base PostgreSQL et n'active pas la recherche vectorielle.

La comparaison vérifie les identifiants et le hash des textes, puis calcule pour chaque entrée :
- la similarité cosinus ;
- l'erreur absolue moyenne ;
- l'erreur absolue maximale.

Le générateur FastEmbed reprend le contrat de requête du navigateur : troncature à 5 000 caractères, segmentation de 500 caractères avec chevauchement de 60 caractères, mean pooling sans normalisation par segment, moyenne des vecteurs de segments puis normalisation finale.

## Procédure locale

Depuis la racine du dépôt :

1. Installer les dépendances optionnelles :
   ```bash
   python -m pip install -r backend/requirements-embeddings.txt
   ```

2. Générer les vecteurs de référence FastEmbed :
   ```bash
   python scripts/compare_legal_embedding_parity.py generate-fastembed \
     --input docs/quality/legal_embedding_parity_inputs.example.json \
     --output /tmp/dikevia-fastembed-vectors.json
   ```

3. Ouvrir `scripts/legal_embedding_parity.html` dans un navigateur connecté à Internet. Sélectionner le fichier JSON FastEmbed, puis lancer le calcul navigateur. Le modèle Transformers.js est téléchargé depuis le dépôt public Hugging Face via jsDelivr lors de la première exécution. Le navigateur traite les textes localement ; ils ne sont pas envoyés à une API Dikévia.

4. Télécharger l'export navigateur, puis comparer :
   ```bash
   python scripts/compare_legal_embedding_parity.py compare \
     --browser browser-legal-embeddings.json \
     --fastembed /tmp/dikevia-fastembed-vectors.json \
     --output /tmp/dikevia-embedding-parity-report.json
   ```

Les fichiers d'export peuvent contenir des textes de questions et des vecteurs ; les conserver localement et ne pas les committer.

## Interprétation

- Une similarité cosinus proche de 1 indique que les deux vecteurs ont une direction proche ; cela ne prouve pas que le modèle retrouve les bons textes juridiques.
- Une divergence doit être investiguée par entrée, notamment en vérifiant la version du modèle, les poids ONNX, le tokenizer, le pooling et la troncature.
- Aucun seuil de tolérance n'est déclaré ici comme validé. Il faut d'abord observer les mesures réelles et leur stabilité.
- Cette mesure technique ne remplace pas l'évaluation de la pertinence du retrieval sur des questions et documents juridiques représentatifs.

## Sécurité d'activation

Le code active désormais la recherche vectorielle par défaut (`VECTOR_SEARCH_ENABLED=true`), mais un paramètre d'environnement Render peut remplacer cette valeur. Le passage de ce protocole n'est pas encore attesté : la parité numérique des embeddings navigateur/FastEmbed et la pertinence du retrieval doivent être mesurées avant de considérer pgvector comme validé en production. La recherche vectorielle ne s'exécute que si le frontend reçoit le feature flag actif et transmet un vecteur de 384 dimensions. Ne pas modifier les paramètres d'environnement Render ni déployer sans autorisation explicite. Prévoir une procédure de retour arrière en désactivant le feature flag.


## Audit documentaire sur Neon staging

L’audit utilise le rôle dédié `cfdt_juris_ingest`, vérifie le marqueur de branche
et ouvre une transaction PostgreSQL en lecture seule. Il exclut les documents
réservés aux tests et exporte les références publiques sans extrait de texte.

Le mode par défaut audite le classement vectoriel des 100 questions FPT.
Le mode `comparison` lance les requêtes lexicale et hybride du backend sur les
mêmes questions et à la même date. Les deux classements sont comparés avant le
reranking et les contrôles d’applicabilité de Juris. Les latences du rapport
couvrent la recherche documentaire, hors calcul des embeddings.

```bash
PYTHONPATH=backend:scripts python scripts/audit_staging_vector_retrieval.py \
  --pilot --method comparison --as-of 2026-12-02 --top-k 5
```

Le workflow manuel **Dikévia — audit corpus juridique staging** propose aussi le
profil `comparison-pilot`. Il conserve le rapport des 15 cas comme artefact GitHub.
Le rapport inclut un test additionnel par famille présente dans l’index public.
Ce test recherche le titre d’un document échantillonné et relève son rang.
Il mesure la retrouvabilité du document sur son titre.

Pour calculer Recall@k et MRR@k, fournir `--judgments` avec un objet JSON dont
`status` vaut `HUMAN_VALIDATED` et dont `as_of` indique la date documentaire ISO. Son champ `cases` associe chaque identifiant de
question jugée à une liste d’objets `source_type` et `source_id` pertinents,
confirmés par le réviseur. Les identifiants sont ceux du classement et la date
de l’audit doit correspondre à celle de la revue. Les cas non jugés figurent
dans la couverture. Ils ne contribuent pas aux scores. Un passage répété du
même document ne compte qu’une fois dans le rappel. Le rang réciproque utilise
la position du premier résultat pertinent.

Sans jugements, le rapport fournit la présence de résultats et les latences
observées. Les scores de pertinence restent à `null`.
