# Legal GraphRAG — alimentation versionnée

Migration 040: table de renvois explicites CITES. Elle ne contient pas les textes
des documents, n'établit pas l'applicabilité d'une règle et ne modifie pas les
documents, leurs versions, les fragments ni les embeddings.

Le script examine les versions nationales accessibles, indexées en FULL_TEXT,
dont le registre autorise le texte intégral. Les sources institutionnelles
conditionnelles doivent aussi disposer de l'approbation individuelle requise.
Les archives privées et les documents des collectivités restent dans leur
parcours d'accès propre. Aucun contenu privé n'est exporté.

Mode simulation (par défaut), sur la branche staging uniquement:

    PYTHONPATH=backend python scripts/backfill_legal_version_citations.py --limit 100

Le DSN existant LEGAL_CORPUS_INGEST_DATABASE_URL doit être fourni par le mécanisme
de secrets habituel. Ne jamais le copier dans la commande ou les journaux.

Le résultat indique les comptes de versions et renvois par collection, le nombre
de versions dont l'extraction a rencontré une limite, et next_after pour
reprendre le parcours. La simulation ne nécessite pas la table 040.
La limite est de 1000 versions par exécution, 128 références par version et
200000 caractères explorés (avec recouvrement). Ces limites ne garantissent pas
une couverture complète. Les versions hors périmètre ne sont pas comptées.

L'option --apply nécessite une migration 040 préalablement validée et appliquée
par la procédure DBA contrôlée, le rôle d'ingestion non privilégié et le marqueur
staging. Ne pas l'utiliser avant autorisation. L'insertion est idempotente et
liée au hash de la version. Les anciens renvois ne sont plus visibles si le hash
change. Les clés des renvois sont uniquement des identifiants de textes.

La consultation du graphe persistant par Juris sera raccordée séparément.
La présente version ne déclenche aucun backfill au démarrage du serveur.
