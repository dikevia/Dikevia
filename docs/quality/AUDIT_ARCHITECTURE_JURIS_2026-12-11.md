# Audit de la chaîne Juris FPT

Référence de code `740efbe10bdbca4bc85428a7e668d68d22512692`. Le pilote GitHub Actions `48764288110`, artefact `16512615254`, a interrogé Neon en lecture seule. La recette S24 citée repose sur des traces communiquées par l’opérateur. Les profils de latence mesurent des périmètres différents.

## Parcours et responsabilités

| Étape | Composant | Entrées et sorties |
|---|---|---|
| Réception | `main.ask` | Identité, réglages FPT, conversation, références de pièces et droits. Résout le contexte employeur dans le tenant et prépare les lectures à portée RLS. |
| Qualification | `legal_qualification`, `legal_search_plan`, `legal_coverage` | Déclarations, contexte et demandes produisent les axes existants. La planification IA est optionnelle et les requêtes restent bornées. |
| Recherche initiale | `legal_corpus`, `cgfp`, connecteurs Légifrance et CETAT | Requêtes Neon lexicales ou hybrides, photographie CGFP, identification de versions officielles et résultats jurisprudentiels. Le code, LODA et CETAT disposent déjà de voies distinctes. |
| Approfondissement | Orchestrateur et graphe | Recherche par référence, liens vers les dispositions complémentaires, second passage optionnel de planification. Une référence trouvée sert de piste avant vérification. |
| Consultation et contexte | Connecteurs CETAT et corpus locaux | Consultation des décisions sélectionnées. Les lectures employeur et personnelles restent soumises à leurs contrôles de portée. Les pièces ne constituent pas une preuve normative. |
| Préparation des preuves | Orchestrateur, `legal_assurance`, cross-encoder | Déduplication, pertinence thématique, champ, date, intégrité, pertinence sémantique facultative et classement. Sélection bornée des passages qui peuvent alimenter la synthèse. |
| Synthèse | `ai_provider.analyze_question` | Le modèle reçoit le dossier de preuves autorisé. Le routage Groq public applique les contrôles d’éligibilité existants. |
| Contrôle et restitution | `legal_assurance`, `ai_provider.verify_claim_entailment`, orchestrateur | Contrôle des citations exactes, de leur portée et du lien entre propositions et preuves. Restitution des affirmations retenues et des points restant ouverts. La route termine la gestion de la conversation et des compteurs. |

La pertinence documentaire, l’admissibilité pour une affirmation et l’autorisation d’envoi répondent à trois questions différentes. Le contrôle de provenance est répété aux frontières de préparation, d’envoi et de validation. Le supprimer sur la seule base de ce recouvrement rendrait les appels directs moins sûrs. Les parcours explicites d’expérimentation restent référencés par les routes et leurs réglages. Leur faible usage en parcours ordinaire ne démontre pas qu’ils sont inaccessibles.

## Mesures et écart de latence

| Mode pilote, 15 questions | P50 avec embedding | P95 avec embedding | Questions avec 12 candidats |
|---|---:|---:|---:|
| Lexical | 221 ms | 1 986 ms | 15 |
| Vectoriel | 79 ms | 546 ms | 15 |
| Hybride | 242 ms | 432 ms | 15 |

Le JSON indique `human_judgments_provided=false` et aucune requête évaluée en Recall@12, MRR ou nDCG. Sur 180 résultats par mode, le vectoriel compte 42 occurrences CGFP et 22 LEGI. L’hybride en compte 4 et 10 et présente davantage de décisions dans la collection Justice administrative, 51 occurrences contre 32. Le lexical en compte 47. Ces données justifient un essai à budget constant de diversification des familles. Elles ne justifient ni un changement de fusion ni une augmentation du nombre de recherches.

Sur la trace S24 à 60,2 s, le relevé indique 29,6 s de recherche initiale, 7,4 s de reclassement, 3,4 s de synthèse et 18,0 s de vérification avant timeout. La recherche initiale combine notamment une planification à 4,7 s, plusieurs recherches Neon totalisant près de 9,9 s sur leur branche, et une branche PISTE à 11,1 s. Certaines opérations se recouvrent. Le relevé du pilote mesure une recherche isolée et ne suffit pas à estimer ces étapes. Les deux traces historiques ne permettent pas d’estimer une distribution de latence de production.

L’instrumentation d’admission déjà intégrée sépare les rejets thématiques, de champ, de rôle, d’intégrité et d’applicabilité. Les contrôles de citations et de vérification contradictoire interviennent après la sélection. Les ruptures documentaires peuvent être rapprochées par identifiant de requête sans agréger des traces de plusieurs versions.

## Expérience retenue

CETAT et les consultations anticipées utilisent désormais le même mécanisme borné de lecture et de mise en cache des résultats achevés dans le tour. Le drapeau `JURIS_PARALLEL_REGULATORY_PREFETCH_ENABLED`, désactivé par défaut, permet d’anticiper une seconde requête réglementaire déjà prévue pour la date courante. Une consultation anticipée réussie est réutilisée. Si cette seconde consultation échoue tôt, le parcours ordinaire peut encore l’effectuer dans son budget existant. Les recherches issues du graphe, du corpus ou d’une date historique conservent leurs étapes.

| Ablation simulée, avant l’assemblage du corpus | P50 désactivé → activé | P95 désactivé → activé | Appels de connecteurs simulés |
|---|---:|---:|---|
| 15 questions pilotes | 120,93 → 120,29 ms | 132,72 → 125,69 ms | Identiques par question |
| 100 questions FPT | 117,96 → 117,30 ms | 145,47 → 135,82 ms | Identiques par question |

Rejouer les deux jeux depuis la racine du dépôt avec `PYTHONPATH=backend python3 scripts/ablate_juris_regulatory_prefetch.py`. Le simulateur remplace les réponses des connecteurs par des listes vides et applique les mêmes délais dans les deux bras. Toutes les réponses relèvent donc du parcours documentaire sans conclusion. Les mesures portent sur l’ordonnancement. La validation juridique, les abstentions, la consommation de ressources et la latence de bout en bout sur S24 exigent des réponses réelles et une comparaison appariée.

La priorité de la recette suivante est de mesurer par tour les recherches externes, le nombre de preuves par besoin, les motifs de refus d’admission, la durée de reclassement et le budget de vérification. Les références candidates des deux jeux servent de points de départ pour la revue humaine.
