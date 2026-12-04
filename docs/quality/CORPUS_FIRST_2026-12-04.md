# Recette documentaire Corpus First du 4 décembre 2026

## Périmètre mesuré

Les vingt questions de `benchmark/corpus_first_20.json` ont été jouées sur Neon en recherche publique unitaire. Pour chaque question, les requêtes SQL de `808ae3b1` et du correctif ont été exécutées en mode lexical puis hybride. La date de consultation est le 4 décembre 2026. Pour l’hybride, le même export ONNX de MiniLM a produit les vecteurs dans les deux versions, avec pooling moyen masqué et normalisation L2. Les recherches excluaient le BIP privé. Le fichier `corpus_first_20_retrieval_2026-12-04.json` fournit les identifiants publics des cinq premiers résultats, le rang de CDG59 le cas échéant et les collections retrouvées dans le top 20.

Chaque recherche correspond à la question brute. Le test ne déroule pas la planification, les recherches par axe ou par article, le classement final de l’orchestrateur, le cross-encoder, Gemini, ni le contrôle des affirmations. Les positions mesurées indiquent la récupération, sans jugement de pertinence juridique.

## Comparaison des recherches

| Indicateur | Lexical avant | Lexical après | Hybride avant | Hybride après |
| --- | ---: | ---: | ---: | ---: |
| Questions exécutées | 20 | 20 | 20 | 20 |
| CDG59 pour CF20-15 | Hors top 20 | 6 | Hors top 20 | 7 |
| CDG59 pour CF20-16 | Hors top 20 | 8 | Hors top 20 | 10 |
| Nombre de collections distinctes dans l’ensemble des top 20 | 9 | 9 | 10 | 9 |
| Candidats normatifs consolidés en vigueur, hors snapshot CGFP | 0 | 0 | 0 | 0 |

Les deux questions TPT retrouvent désormais CDG59 dans la limite de douze candidats par recherche utilisée par Juris. Le 15ᵉ rang cité dans la mission correspondait à une autre sonde. Sur CF20-10, CNFPT sort du top 5 hybride et reste dans le top 20. Sur CF20-16, le snapshot CGFP sort du top 20 hybride de la question brute. La recherche d’articles exacts du code continue de faire l’objet de requêtes distinctes dans l’orchestrateur. Une revue de pertinence sur les réponses reste nécessaire pour évaluer ces changements de classement.

## Couverture et continuité

- Inventaire de la branche Neon recensant les 49 textes locaux et la table de refroidissement PISTE. 5 222 documents du corpus partagé et BIP compris, 8 802 passages avec index lexical et vecteur, dont 100 fiches BIP sous restriction. Le décompte judiciaire sur les métadonnées donne 157 décisions CE, 91 CAA et 415 TA.
- Le corpus contient un snapshot CGFP, la jurisprudence, des fiches Service-Public et des ressources institutionnelles et syndicales. Il ne contient pas de lot de versions consolidées de lois, décrets ou arrêtés attesté par les types de sources. Le snapshot et les guides ne remplacent pas ce lot.
- Les tests contrôlés simulent une réponse PISTE, un refus 429, un délai dépassé et une panne réseau. Dans les quatre cas, un texte normatif local conforme est envoyé à la synthèse. Quand le modèle simulé est indisponible, l’extrait local reste accessible et le statut reste NON_VERIFIE. Deux recherches PISTE simultanées et identiques déclenchent un seul appel HTTP lors du test du connecteur. Le partage cesse à la fin de la requête.
- Les passages BIP restent réservés au fondateur et hors entrées Gemini. Les tests de confidentialité et de RLS vérifient les barrières applicatives. Les mesures SQL n’exportent ni passage ni identifiant BIP.
- Sur Render, le parcours de chat exige Auth0. Le rejeu complet sur les deux scénarios PISTE n’a pas été exécuté faute de session de recette. Les taux de vérification, d’abstention, de réponses exploitables, la justesse humaine et les latences de bout en bout ne sont donc pas mesurés. Les recherches directes sur Neon n’ont consommé aucun appel Gemini ou PISTE.

## État de référence

Le backend `808ae3b1` est le point de comparaison documentaire et le déploiement Render observé avant modification était `dep-dc91r6ff3r2c73aiumj0`. La CI GitHub 47239331015 est verte. L’ancienne campagne Android `9.json` concernait une autre version et seulement onze questions. Ses onze abstentions et son P95 à 20,020 s ne constituent pas une mesure avant/après des vingt questions de cette recette.

## Révision servie et vérification de la base

La comparaison a été rejouée sur `neondb` de la branche `dikevia-corpus-ingestion-test`, identifiée par correspondance de l'empreinte journalisée par Render. Le fichier JSON reprend cette seconde campagne. Les quatre classements CDG59 sont identiques à ceux mesurés sur la branche Neon par défaut.

Le registre de la branche servie était à 036. Le trigger de la migration 037 était déjà en place, et les 8 802 vecteurs lexicaux correspondaient au calcul prévu par le fichier de migration. La migration 037 a été réconciliée dans le registre sans réécriture des passages. La table et les droits runtime de 038 ont été appliqués dans la même transaction, sans importer ni réindexer les documents. Après l'opération, la base compte toujours 8 802 vecteurs MiniLM, 8 802 passages lexicalement indexés et 100 fiches BIP privées.

- [Correctif applicatif 15ef6021](https://github.com/dikevia/Dikevia/commit/15ef602119a5ef1604e28c17dc7085b917b18962)
- [CI complète du correctif avec 1 962 tests](https://github.com/dikevia/Dikevia/actions/runs/47286554545)
- [Render dep-dc96ejvlk1mc73duvjj0](https://dashboard.render.com/web/srv-dc1uv4l6e07s73eflsd0/deploys/dep-dc96ejvlk1mc73duvjj0), en ligne et SHA exact confirmé par [l'indicateur de santé](https://dikevia-vector-beta-staging.onrender.com/ready).
- [Sonde PISTE bornée](https://github.com/dikevia/Dikevia/actions/runs/47286609300), arrêtée avec `BLOCKED_CONFIGURATION` faute d'identifiants PISTE sur ce workflow. Elle ne permet pas de déduire le statut de PISTE depuis Render.
