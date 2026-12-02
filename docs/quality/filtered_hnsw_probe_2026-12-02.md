# Audit de rappel vectoriel filtré — 2 décembre 2026

## Périmètre et état
Sondes SQL en lecture seule sur la branche Neon dikevia-corpus-ingestion-test, neondb, pgvector 0.8.7. La branche production distincte possède également pgvector 0.8.7 et 8 802 passages avec embedding_384. Ne pas confondre les deux branches. Aucun changement de schéma, aucun modèle payant.

Base de code initiale : f2e13a0d379ad0594c4fdb8fb5b3ad70dd78c7ce, déjà live sur Render (dep-dc89nal9fdbs73b3bmcg).
Correctif : 7d429c5b0d5f1d6b87d02dfb9e9a6cd958486a88.
Test : ef466e953403f9e458b84ecaae296cc3fa8ef2bc.

## Sondes
Vecteurs MiniLM existants de passages publics dont le titre contient L822-22, L430-1, L134-5, pas de vectorisation de questions utilisateur. Limite 120, mêmes jointures et filtres de dates (2026-12-02), content_kind FULL_TEXT, modèle/dimensions, private_test_only exclu, app.private_cig_corpus=off. Requête vectorielle isolée, pas la requête hybride complète. Comparaison exacte par enable_indexscan=off et enable_bitmapscan=off. Les réglages sont SET LOCAL dans une transaction. Délai SQL limité à 8 s. Aucun texte documentaire ni identifiant de passage exporté dans ce compte rendu.

| Configuration | L822-22 (intersection/120) | L430-1 | L134-5 |
|---|---:|---:|---:|
| exact | 120 | 120 | 120 |
| ef_search=160, iterative_scan=off | 120 | 111 | 120 |
| ef_search=160, iterative_scan=strict_order | 120 | 120 | 120 |
| ef_search=40, iterative_scan=strict_order | 119 | 120 | 120 |

Les trois configurations approximatives retrouvent les 10 premiers voisins exacts (intersection des ensembles top 10) dans ces trois sondes. Ce n'est pas une mesure de pertinence juridique ou de rappel sur des questions réelles.

EXPLAIN ANALYZE BUFFERS sur un sous-classement, vecteur source L822-22, fenêtre row_number, limite 120 :
- ef_search=40, off : 37 lignes, 472,358 ms.
- ef_search=160, off : 120 lignes, 256,603 ms.
- ef_search=40, strict_order : 120 lignes, 6,766 ms.
- parcours exact sans index scans : 120 lignes, 970,740 ms.

Ordre séquentiel, cache différent, récupération du vecteur source incluse, une seule répétition. Ne pas interpréter ces latences comme un gain causal ou une performance de bout en bout. Les plans approximatifs utilisent legal_chunks_embedding_384_hnsw. La comparaison de cardinalité et d'intersection a été effectuée dans une seconde transaction.

## Décision
Conserver ef_search=160, ajouter SET LOCAL hnsw.iterative_scan = strict_order uniquement à la transaction de lecture hybride lorsqu'un vecteur est fourni, après la configuration RLS existante. Ne pas modifier les filtres SQL, les dimensions, le modèle, le budget global ou la politique de validation. Tester aussi l'absence du réglage sur la branche lexicale. Compatible avec les versions 0.8.7 constatées. La CI du SHA exact et une mesure bout en bout restent obligatoires avant déploiement. Mesurer aussi la latence et les timeouts sous charge avant d'envisager ef_search=40.

## Solon
Cartes publiques : https://huggingface.co/OrdalieTech/Solon-embeddings-base-0.1 et https://huggingface.co/OrdalieTech/Solon-embeddings-mini-beta-1.1. Base préconise le préfixe exact "query : " pour les requêtes, aucun pour les passages. Mini est EuroBERT-210m, mean pooling, 768 dimensions. Vérifier les formats ONNX et la parité avant adoption, ne pas déployer de code distant non audité. Les scores généraux publiés ne sont pas un benchmark FPT. Conserver MiniLM et tester Solon dans un espace distinct. Le stockage brut pour 8 802 vecteurs 768 float32 est 27 039 744 octets, hors index, métadonnées et overhead. Pas de modèle téléchargé ni de nouveaux vecteurs créés au cours de cet audit.

Codex avait démarré des travaux locaux non publiés : réconcilier ces commits avec ses changements avant de reprendre. Aucun autre changement applicatif ni activation de facturation dans cette intervention.
