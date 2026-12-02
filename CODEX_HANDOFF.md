# Dikévia — reprise technique Codex
État vérifié le 2 décembre 2026 (heure de Paris). Ce document est un point de reprise, pas une certification de livraison.

## Recherche initiale et conséquences pratiques après `05031ebe`

- À 12 h 53 UTC, le tour réel sur le demi-traitement a abouti en 49,485 s avec le statut `PARTIELLEMENT_VERIFIE` et deux citations PISTE vérifiées. La recherche initiale a pris 31,915 s, les documents personnels 3,327 s et la préparation et le filtrage 0,080 s. La sortie PISTE contient 13 articles, trois résultats réglementaires et dix métadonnées CETAT. Quatre requêtes LODA et la recherche Neon ont atteint un délai. La dernière consultation CODE a été enregistrée près de 14 s avant la fin de la recherche PISTE.
- Le premier lot CODE, LODA et CETAT démarre en parallèle de l’index CGFP local. Les références supplémentaires découvertes dans cet index restent consultées par CODE dans la limite de requêtes existante. Les appels PISTE réutilisent un client HTTP pendant le cycle de vie FastAPI, avec la même limite de quatre appels simultanés. Les traces séparent désormais la planification, l’index CGFP et les branches PISTE. Aucun plafond de recherche ou contrôle de citation n’a été abaissé.
- Une simulation avant/après sur sept tours par version, avec les mêmes délais amont, a mesuré 277 puis 194 ms en médiane sur la seule phase initiale. Un nouveau tour authentifié sur la version déployée est nécessaire pour mesurer le gain Render.
- Juris demande le mode de décompte lors de la recherche et met la conséquence pratique en premier. Les deux validations contrôlent le rang d’un jour. Le 91ᵉ jour doit être cité dans l’extrait ou découler d’un seuil explicite au-delà de 90 jours. L’argument juridique, le régime, la période de référence et le cas déclaré restent soumis aux vérifications ordinaires. Les articles L. 822-2 et L. 822-3 restent les références confirmées du test. La fiche publique F490 illustre le décompte et ne devient pas un fondement juridique autonome.
- Tests locaux de cette étape : 1 823 réussis et 10 ignorés, contrôle Ruff et audit des variables d’environnement réussis.

## Reprise Juris après `4e372522`

- `cc06ecf1` a passé la CI `46867107090`. `4e372522` a passé la CI `46870492770` et `/ready` a confirmé cette révision sur Render. Ce dernier commit contient les recherches ciblées dans Neon et `JURIS_STAGE_TIMING`. Les modifications concurrentes de `main` ont été intégrées en avance rapide.
- Sur l’ancienne révision `3e841059`, le tour du 2 décembre à 10 h 30 UTC s’est terminé en 59,4 s avec `ANSWER_GENERATION_TIMEOUT`. Neon a atteint son plafond de 14 s. PISTE a rendu 14 articles et 13 métadonnées CETAT avec cinq délais expirés. Les traces historiques situent 29,6 s entre ce retour PISTE et la fin de la préparation documentaire. Elles ne permettent pas d’attribuer cet intervalle à une phase précise. Aucun tour authentifié n’était disponible dans les nouvelles traces au moment du diagnostic.
- La préparation ne recommence plus les contrôles de pertinence déjà destinés à l’étape dédiée et réutilise le contrôle de champ des décisions CETAT admises. La normalisation Unicode conserve les anciennes frontières lexicales. Dans un microbenchmark local sur un texte synthétique de 119 700 caractères, la médiane de 75 normalisations est passée de 993 à 707 ms sur cinq répétitions. La mesure porte uniquement sur cette opération CPU.
- Le cross-encoder facultatif attend au plus une seconde, conserve le classement déterministe si nécessaire et partage un seul créneau CPU par processus jusqu’à la fin effective de son inférence. Les étapes IA optionnelles laissent du temps à la génération et à la validation contradictoire.
- L’indicateur de dépassement déjà consommé par le benchmark inclut les délais de génération et de vérification qui bloquent la conclusion juridique. Il distingue les indisponibilités de quota. Les tests simulent notamment la question « À partir de combien de temps en arrêt je serai à demi-traitement ? » et vérifient que le secours documentaire reste présent avec le bon indicateur.
- Vérification locale de cette étape : 1 808 tests réussis, 10 ignorés, Ruff et audit des variables d’environnement réussis.
- `dbfc257a` a passé la CI `46878489006`. Le déploiement Render `dep-dc80n2om7kps73fa7csg` a été déclenché sur ce SHA après succès.
- Neon confirme un passage FULL_TEXT, vectoriel et lexical pour chacun des articles L822-2 et L822-3 du CGFP. Leur version stockée est `UNKNOWN`. La version en vigueur doit donc être confirmée séparément.
- La recherche lexicale accepte plusieurs formes d’apostrophes et de traits d’union. Elle ajoute des mots-clés juridiques pour une faute unique et non ambiguë dans le vocabulaire du référentiel, tout en gardant la question originale prioritaire. Les sigles courts restent inchangés et « cet article » n’active plus la recherche sur le compte épargne-temps. La suite locale après ces modifications compte 1 815 tests réussis et 10 ignorés.
- `02ade352` a passé la CI `46879098516`. L’audit Neon en lecture seule `46879153029` a retrouvé cinq références pour 15 questions sur 15 en lexical et en hybride. Les 18 titres de contrôle ont été retrouvés au premier rang. Les p95 documentaires observés sur ce passage sont de 3,13 s en lexical et 1,90 s en hybride. Les résultats varient entre exécutions et la pertinence reste à juger.
- Lorsque la correction orthographique active de nouveaux termes juridiques, la recherche privilégie les titres contenant le terme retrouvé. Comparaison SQL en lecture seule sur Neon : « détachemnet » retrouve la fiche Service-Public F543 au rang 1, contre 3 après la correction orthographique seule. « disponnibilité » retrouve la fiche F544 au rang 1, alors que la mise à disposition était première et F544 hors des cinq résultats. Le SQL final retrouve également au premier rang chacun des articles L822-2 et L822-3 du snapshot sur demande exacte. Suite locale finale : 1 816 tests réussis, 10 ignorés. Les recherches larges, la fusion et les contrôles d’admissibilité restent actifs.
- La mesure de bout en bout sur les questions FPT, le taux de dépassements et la note juridique attendent une session Auth0 de recette et des jugements humains sur les réponses. Le navigateur de recette affiche « Session non connectée ». Les résultats disponibles sur la recherche Neon seule sont documentés dans l’audit des sources ci-dessous.

## Audit de l’exploitation des sources

- Inventaire de la base utilisée par Render, écarts de couverture, suivi de transmission et sondes PISTE dans `docs/quality/AUDIT_SOURCES_JURIS_2026-12-02.md`.

- L’audit Neon exclut les sources réservées, exporte seulement les références et compare les modes lexical et hybride sur les 15 cas pilotes. Il mesure la couverture brute et les latences documentaires. Recall@k et MRR@k restent indéterminés jusqu’à réception de jugements humains. Voir `docs/quality/legal_embedding_parity.md`.

## Recette et admission documentaire

- Le collecteur Python exige le SHA du déploiement. Il vérifie la révision avant la collecte, pour chaque réponse et à la reprise d’un fichier JSONL. La révision, le temps observé et le dépassement du plafond Juris suivent chaque cas jusqu’à la grille de revue.
- Le collecteur refuse l’export des réponses qui citent des documents privés. La recette vérifie séparément le seuil de 93 % d’exactitude juridique, l’absence d’erreur majeure ou critique et le taux de dépassement du plafond Juris strictement inférieur à 1 %.
- Les documents locaux admis pour la génération suivent la même règle de consentement, de validation, de dates et d’intégrité que le filtre documentaire amont. Le modèle reçoit en priorité les preuves déjà admises quand la liste est tronquée.
- La collecte Auth0, la revue juridique, le rappel documentaire sur des références jugées pertinentes et la recette sur téléphone restent à effectuer. Le plafond de comptes Render reste à un.

## Vérifications de la reprise à partir de `0639b219`

- Le serveur expose `CONDITIONNEL` aux clients qui en déclarent la prise en charge. La CI couvre la projection du statut pour les anciens clients. La décision repose sur une condition structurée conservée après la validation de la citation et le contrôle contradictoire. L’API historique conserve `PARTIELLEMENT_VERIFIE`. Le nouveau web affiche « Sous condition » et l’historique conserve les deux représentations.
- L’empreinte de connexion loguée par le processus Render de `0f5d4c76` correspond à `neondb` sur Neon `dikevia-corpus-ingestion-test` (`br-billowing-haze-bd5a1cns`). La table de quota existe sur cette base. La migration 033 est enregistrée, et la politique RLS par utilisateur est active et forcée. `BETA_MAX_USERS=1` est le plafond distinct d’admission des comptes. La facturation est désactivée.
- Deux abstentions antérieures à la reprise apparaissent dans les journaux Render accessibles, à 38,5 s et 48,2 s. Les deux traces montrent l’expiration de la recherche Neon, des échecs PISTE et un démarrage de génération sans étape contradictoire enregistrée. Le motif final et les codes HTTP PISTE sont absents de ces traces historiques. Les journaux de diagnostic de la reprise rendent ces cas distinguables sans enregistrer le contenu des questions.
- La recherche Neon conserve les lots déjà obtenus à l’expiration d’une requête. L’affinage écarte les variantes orthographiques des axes déjà traités et réutilise les réponses PISTE reçues pour une même recherche. Le corpus réévalué lors d’une relance utilise la question résolue à partir du contexte de ce tour. Les gardes juridiques restent actives après le classement documentaire.
- La collecte de réponses authentifiées et l’ouverture de l’APK sur un appareil restent à confirmer. Les références FPT et les résultats du benchmark attendent une revue juridique humaine.

## Vérifications de la reprise du 2 décembre

- À 00 h 55 UTC, `/ready` confirmait `b4d4e5b53b9894d2f9e5dd5134b202ea2f0822c5` sur Render (`dep-dc7moj95efls73dum8eg`). La CI de ce SHA a réussi 1 775 tests, dont les tests PostgreSQL RLS et pgvector. Un appel de chat sans session a reçu HTTP 401.
- Les réponses de secours conservent les pistes publiques recueillies et limitent les citations aux passages dont l’intégrité et la pertinence directe sont établies. Les hypothèses factuelles structurées sont incluses dans la proposition entière soumise à l’entailment. Le champ API `verification_status` conserve ses trois valeurs.
- Le budget PISTE est partagé par les appels et les résultats terminés sont conservés lorsqu’un autre appel expire. Les plans sémantiques contenant des requêtes exploitables poursuivent la recherche. Les réponses JSONL du collecteur sont directement utilisables pour la revue et le collecteur résume leurs latences p50 et p95.
- La branche Neon `production`, base `neondb`, compte 5 222 documents et 8 802 passages FULL_TEXT, tous dotés d’un vecteur lexical et d’un embedding 384 dimensions. GIN et HNSW sont présents. Un plan de recherche vectorielle isolé utilise l’index HNSW 384.
- Dans cette base, `chat_daily_question_usage` est absente et le registre ne contient ni 030 ni 033. Ce relevé historique concerne la branche Neon `production`.
- Le build Android #173 a produit deux APK de débogage dont les signatures ont été vérifiées. La recette sur appareil et la collecte authentifiée restent ouvertes. Les références FPT attendent la revue juridique humaine.

## Mission et contraintes du propriétaire
Développer une bêta fiable d'assistance juridique pour la fonction publique, prioritairement territoriale et représentants syndicaux. Agir en architecte senior IA/RAG/NLP, PostgreSQL/pgvector, Python/FastAPI et SI juridique. Priorité à Juris, pas de nouvelles fonctionnalités accessoires. Gratuité intégrale pendant la bêta : aucun changement de plan, aucune activation payante, aucun TinyFish. Préserver les données, l'isolation des organisations, l'accès fondateur gratuit illimité, le pilote de cinq utilisateurs (5 questions/jour, 30 jours). Ne pas supprimer de données ni exposer de secrets ou de documents à accès restreint. Corrections ordinaires non destructives autorisées sans confirmation intermédiaire. Respecter les approbations imposées par les outils. Si blocage, le documenter, travailler sur une tâche indépendante sûre, puis revenir au blocage. Éviter les modifications concurrentes avec les autres agents.

## Architecture actuelle
- Dépôt dikevia/Dikevia, branche main. Backend FastAPI et interface web sur un service Render gratuit dikevia-vector-beta-staging (déploiement manuel après CI). Android natif Compose / AppAuth / Retrofit, Auth0 OIDC Google. Le backend est commun aux clients.
- Neon PostgreSQL production, recherche hybride lexicale GIN et pgvector HNSW, embeddings 384 dimensions sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2, fusion RRF. Au dernier comptage réel : 5 222 documents juridiques, 8 802 passages FULL_TEXT, 8 802 avec embedding_384 et 8 802 avec search_vector. Ce sont des passages, pas autant de documents. Le comptage ne prouve ni pertinence ni applicabilité.
- Sources : CGFP local, PISTE Légifrance (CODE/LODA/CETAT), jurisprudence administrative, référentiels institutionnels et professionnels, documents locaux sous contrôle d'accès. Ne pas promouvoir les guides, métadonnées ou sources privées au rang de preuves normatives. Séparer provenance, pertinence et applicabilité.
- Gemini gratuit, modèles et fallbacks autorisés uniquement. Pas de changement de fournisseur payant.

## État de livraison
Vérifier à chaque reprise le HEAD effectif, la CI pour ce SHA exact, le statut Render et les opérations concurrentes. Ne jamais supposer que le dernier commit est en production.
- Version Render confirmée live : b60e1a79bbe4e0a86d5c3a989e6aa0966fa5ae82, déploiement dep-dc7lsqajnfac73a9999g terminé à 00:55:58 le 2 décembre, CI verte (capture utilisateur, 2 min 36 s).
- HEAD applicatif avant ce document : fdd771ba138843d4e879eb864105e2da41145e42. CI non confirmée ; ne pas déployer à l'aveugle. Le connecteur GitHub utilisé précédemment ne liste que les runs liés aux PR. Une réponse vide n'est pas une CI verte ni une CI échouée. Utiliser les capacités CI disponibles dans l'environnement Codex.
- Dernière CI dont le nombre exact de tests est documenté : 1 762 réussis sur a9b76cdf88eecbeb86ae988de8a37ab6cd73c1ac. Ne pas attribuer ce résultat aux commits plus récents.
- Android build #172 vert : limitation attente embedding natif 90 s -> 2,5 s. C'est un plafond d'attente, pas une mesure de vitesse réelle x36. Installation exacte de la dernière APK non confirmée.
- Aucun benchmark juridique validé de la dernière version, aucun taux de fiabilité démontré.

## Corrections récentes
- 039099d : borne d'attente embedding Android à 2,5 s.
- e24b834 / c92c885 : budget partagé des tentatives Gemini et test du fallback.
- c13e93a / 08f6c65 : suppression du verrou lexical sur le classement vectoriel, test des filtres conservés.
- b1c83e0 : réglage HNSW ef_search=160 sur la requête concernée ; vérifier effet réel.
- ca131ad / ee349ad : regroupement des appels de contexte RLS et test.
- 6785f0e / 5edf73c : parallélisation Neon/PISTE et bornage du budget vectoriel.
- 33e416f / 907cfde / 5dcf802 : planification IA, langage naturel, clarification seulement si recherche utile impossible, correction de contradictions sur le champ d'application.
- b4b6084 / d8bcc68 / 0572444 / 68707e4 / 68ba2a8 / b06bc9a / 418f5d0 / d6a6bf0 : axes et pistes documentaires conservés en cas de réponse non vérifiée ou timeout, extraits publics bornés, tests partiels. La préservation des sources intervient encore tardivement.
- 3d80cde : prompt de génération conditionnelle (ne pas supposer les faits manquants).
- b60e1a7 : préfixe visuel « Hypothèse conditionnelle » après validation, basé sur formulations explicites ; ne constitue pas un quatrième statut juridique.
- cf8729f : test de rendu conditionnel et conservation des citations.
- 6d49a05 : contrôle d'intégrité des citations ajouté au parcours de restitution documentaire normal.
- 732fb2f : autorise une tentative d'inférence bornée après un statut catalogue UNAVAILABLE ; les refus explicites restent bloquants.
- fdd771b : paramétrage du test du parcours génération avec catalogue AVAILABLE/UNAVAILABLE.
Les quatre commits applicatifs qui suivaient b60e1a7 ont été validés puis déployés lors de cette reprise.

## Ordre de travail
D'abord terminer les corrections proches de l'achèvement, à faible risque, avec tests et validation :
1. Vérifier la CI du HEAD, réparer les échecs, déployer après réussite, confirmer live.
2. Harmoniser les contrôles d'intégrité et la conservation des résultats intermédiaires dans tous les parcours de secours. Ajouter tests d'absence de fuite, absence de promotion de preuve, citation exacte, timeout avant/après collecte.
3. Corriger l'admission des sources locales réellement admissibles : examiner le cas usable_general_guidance et les gardes de génération dans orchestrator.py. Ne jamais élargir aveuglément les critères probatoires.
4. Supprimer les attentes inutiles et harmoniser les budgets Android/backend/fournisseur, sans affaiblir les contrôles juridiques.

Puis reprendre les chantiers dans l'ordre de l'audit, clôture complète avant le suivant sauf dépendance ou blocage :
1. Raisonnement et validation juridique graduée : une proposition indépendante par règle/condition/exception ; condition structurée explicite, preuve exacte et entailment de la proposition entière ; distinguer incertitude sur faits et incertitude sur droit. Le validateur conserve déjà les claims indépendamment admissibles (valid=bool(validated)); ne pas refaire cette fonction ni relâcher ses exigences. Statut CONDITIONNEL distinct encore absent du Literal AskResponse. Inspecter API, stockage, contraintes SQL, web et Android avant migration ; maintenir compatibilité des clients existants, pas de promotion abusive de statut. Tester cas mixtes, conditions absentes, conditions non prouvées, citations fausses, dates/champs incompatibles.
2. Compréhension générale : planification sémantique réellement générique, formulation familière, fautes, mécanismes implicites, plusieurs régimes possibles, relances et mémoire utile. Réduire dépendance aux axes déterministes obligatoires et aux rustines NBI/RQTH/IFSE. Les pistes de recherche ne sont pas des preuves.
3. Exploitation intégrale du corpus : recherche hybride, reranking juridique, accès simultané aux sources, exploitation des résultats locaux admissibles sans attente inutile de PISTE, isolation maintenue. Vérifier couverture et pertinence par type de source, Recall@k/MRR sur cas représentatifs.
4. Performances : réduire les appels IA successifs lorsque possible, éviter le contrôle catalogue bloquant, planification et recherche concurrentes, restitution partielle utile, budgets globaux et traces par étape. Ne pas confondre timeout configuré et latence mesurée. Conserver validation indépendante des conclusions. Éviter les caches inter-organisations ou versions obsolètes.
5. Contrôles Android, sécurité, accès fondateur et pilote. Vérifier réellement APK, contrat API, authentification, isolation, anonymisation et limites RGPD. Ne pas déclarer conformité sans preuves.
6. Recette sur mini-jeu de questions puis benchmark 100 questions représentatives et revue juridique humaine. Objectifs : >=93 % de réponses juridiquement correctes, 0 erreur grave ou source inventée sur benchmark, <1 % timeout, 2–5 s définition, 5–12 s question courante, 15–25 s complexe. Mesurer aussi abstentions utiles, couverture, pertinence et latences p50/p95. Ces objectifs ne sont pas atteints ou démontrés à ce jour.

## Points d'inspection prioritaires
backend/app/orchestrator.py (~3700 lignes), ai_provider.py, legal_assurance.py, legal_search_plan.py, legal_corpus.py, schemas.py, main.py ; backend/tests/test_chatbot_integration.py, test_v330_legal_preparation.py, test_ai_provider_gemini_fallback.py.
Le budget de travail orchestrateur est 56 s, plafond externe 65 s ; plafonds PISTE 18 s, index 14 s, relevance 5 s, génération 16 s, entailment 10 s. Ces étapes ne sont pas toutes parallèles. Un échantillon historique de logs du 1er décembre a montré de nombreux timeouts et des réponses NON_VERIFIE ; ne pas extrapoler à la dernière version. Refaire mesures après déploiement. 
Cas de régression emblématique : agent déclarant une chute au travail et 92 jours d'arrêt, demandant s'il passe à demi-traitement. Juris retrouvait notamment L822-22 CGFP mais ne formulait pas la réponse. Règle à vérifier dans les textes applicables : maintien intégral du traitement pour fonctionnaire bénéficiant du CITIS, sans présumer la reconnaissance, le statut ou le régime indemnitaire ; régime contractuel à distinguer. Ne pas coder une exception spécifique à cette question.
Vérifier les migrations réellement présentes sur la base utilisée par Render avant toute migration (possible divergence historique observée sur neondb ; non confirmée). Aucune opération destructive. Vérifier les filtres privés dans les deux branches de recherche.

## Discipline de livraison
Lire les instructions existantes du dépôt (AGENTS.md si présent), examiner les commits et diffs avant de modifier. Écrire des tests ciblés, exécuter tests et audits, vérifier CI du SHA exact, déployer après succès, contrôler live et faire une recette réelle. Noter précisément ce qui est implémenté / testé / déployé / validé. Ne jamais déclarer une fonctionnalité terminée faute de preuve. Ne pas inventer de résultats. Maintenir le suivi de ces chantiers, coordonner le travail avec tout agent déjà actif. Aucun identifiant secret dans ce document.
