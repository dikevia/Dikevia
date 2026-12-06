# Dikévia — référence commune des six chantiers

Mise à jour : 2026-12-05. Ce fichier est un registre de suivi, pas une certification juridique.
## Règles
- Un chantier à la fois, clôture sur preuves et tests avant le suivant.
- Conserver les fonctionnalités validées, isoler les changements, ne pas déployer sur la seule foi d'une CI verte.
- Aucun coût supplémentaire, aucune écriture directe en base hors import officiel autorisé.
- Objectifs utilisateur : >=80% réponses juridiquement correctes, moyenne 15 s, zéro erreur juridique grave sur le jeu validé. Mesurer sur les mêmes questions et conditions; validation humaine nécessaire.
- Avant toute modification, vérifier main, PR ouvertes, CI, révision Render et corpus réellement interrogé. Mettre à jour ce registre avec preuve, date et limites. Ne pas dupliquer une fonctionnalité existante.
## Référence vérifiée
- Main avant création du registre : 58a9fa67a8d65fdbb70d6a448aa5fd45c36894b7.
- DILA : 1649 versions, checked_on 2026-12-05, import 47523343276 réussi.
- CGFP snapshot : 4242 versions, aucune portant checked_on 2026-12-05 (champ DILA, ne constitue pas à lui seul une preuve d'obsolescence).
- Dernier comptage : 10527 passages et vecteurs.
- Comparateur de non-régression : PR 156 intégrée; ne certifie pas la qualité juridique.
- Import quotidien : PR 157 intégrée; première exécution automatique non vérifiée.
- Complément documentaire : PR 158, 93ca09026dbe834dd71cd4cc57eb8d8a1df0cb14, CI 47548716274 réussie, NON fusionnée. Conserver en attente chantier 5/4.
- Dernier benchmark connu avant actualisation DILA : 31 questions, 17 abstentions, moyenne 44,910 s; pas de validation juridique humaine.
## 1 — Corpus (MAINTENANCE ; extensions suspendues)
- [x] Import DILA, recherche hybride, PISTE complémentaire, recherche ciblée 2020-592, recherche exacte par article, restitution documentaire existants.
- [x] Actualisation DILA du 5 décembre, programmation quotidienne, intégrité vectorielle constatée.
- [ ] Auditer date réelle et champ du snapshot CGFP, identifier écarts avec versions officielles.
- [ ] Résoudre absence locale 2020-592 : identifier cause et preuve de version applicable, sans assimiler publication JORF à consolidation. Ne pas réécrire la recherche PISTE existante.
- [ ] Tester sur cas réels le secours PISTE existant, y compris version historique et indisponibilité.
- [ ] Vérifier première exécution quotidienne automatique.
- [ ] Étudier reprise incrémentale : intégrité, provenance, chaîne complète; aucune confiance aveugle dans un cache public.
- [ ] Valider couverture, dates, références, isolation des documents privés et non-régression avant clôture.
### Journal corpus — extension CGFP
- Audit Neon : 4242 versions du snapshot en statut UNKNOWN, dates d'effet non renseignées, importées le 25 novembre 2026 ; le snapshot du 31 octobre n'est pas une preuve temporelle autonome.
- Taille physique constatée de la base : 162439168 octets, dont legal_chunks 104775680 octets. Ce n'est pas une mesure du quota facturé.
- PR 159 : prévisualisation législative CGFP livres I–VIII, strictement sans écriture ni vectorisation, sélection historique conservée ; plafond existant de 6000 versions. Head 3b44f23ce1ca60d90e1afe6ccaabc0530297e4af.
- CI 47558562274 et prévisualisation 47558562343 en cours au dernier contrôle. Aucun résultat de couverture réelle validé. Ne pas importer ni fusionner avant examen.
- Décret 2020-592 : déjà présent dans le manifeste et les recherches ciblées PISTE ; absence locale persistante, cause non établie.
- Historique : les autres chantiers étaient suspendus pendant cet audit.
## 2 — NLU (ACTIF)
Reconnaissance des intentions et axes déjà développée. Restant : mesurer sur formulations naturelles, ambiguïtés, questions multilignes, statut et temporalité; préserver contexte et distinctions.
## 3 — Raisonnement (SUSPENDU)
Recherche multi-articles et instructions de raisonnement déjà développées. Restant : mesurer règle/conditions/exceptions/application, cas individuels, compétence/procédure; ne pas confondre preuve et conclusion.
## 4 — Abstentions (SUSPENDU)
Conservation des preuves et restitution littérale déjà développées. Restant : rejouer échecs après actualisation, isoler génération/validation/entailment, préserver affirmations valides sans relâcher preuves.
## 5 — NLG (SUSPENDU)
Détection des aspects et références simplifiées existantes. PR 158 en attente. Restant : réponses directes, claires, utiles, complètes; comparer avant/après sans modifier statut juridique artificiellement.
## 6 — Rapidité (SUSPENDU)
MiniLM Android, HNSW, timings et réduction des appels facultatifs existants. Restant : profiler et optimiser PISTE/RAG/Gemini sous contraintes gratuites, mesurer moyenne/P95 sur jeu identique.
## Décision de priorité — 5 décembre 2026
Le fondateur demande de recentrer les développements sur Juris : corpus existant conséquent, extensions non indispensables suspendues, maintenance officielle conservée. Le corpus n'est pas certifié exhaustif ; les lacunes restent consignées et seules les corrections bloquantes seront traitées. PR 159 en attente de résultats, sans fusion ni import élargi. Chantier actif : NLU, puis raisonnement, abstentions, NLG, rapidité, un à la fois. Avant correction NLU, établir un benchmark de compréhension indépendant de Gemini et de la disponibilité du corpus.
## Clôture
Aucun chantier clôturé à ce jour. Ne pas ouvrir pilote sur la seule réussite des tests logiciels. Les résultats juridiques doivent être évalués séparément.

## Audit transversal — 5 décembre 2026
Audit des conversations accessibles, des 15 exports originaux de la bibliothèque, du code et des traces historiques consignées dans CODEX_HANDOFF.md et docs/quality/FPT50_BASELINE.md ; contrôle direct Neon et Render. Périmètre non exhaustif des conversations, pas de certification juridique ni d'audit de sécurité complet.
- 15 exports, 496 lignes de réponses, 484 request_id distincts ; 19.json est inclus dans 20.json (mêmes request_id). Tous les exports indiquent HUMAN_REVIEW_NOT_PERFORMED, reliability_percent null. Le statut partiel n'est pas une conclusion juridiquement validée.
- Comparaison de questions identiques : 15→19, 12 communes, abstentions 3→1, moyenne 35,194→30,362 s. 19→01, 12 communes, abstentions 1→6, moyenne 30,362→49,827 s ; pertes FPT-002 à FPT-006. 20→01, 31 communes, abstentions 15→17, moyenne 34,888→44,910 s ; pertes 002–006, gains 013/025/028. Conditions non contrôlées : fraîcheur DILA et disponibilité IA notamment.
- Dernier export 01.json : 31 questions, 17 abstentions, 14 partielles, hybride 30/31, 1 délai serveur, moyenne 44,910 s, P95 55,986 s. Aucun benchmark post-renouvellement DILA retrouvé.
- 20.json, 25 abstentions : 10 sans affirmation exploitable, 9 validation initiale, 4 indisponibilité génération, 2 contradictoire. Recherche initiale moyenne 24,51 s ; génération 2,65 s ; contradictoire 2,10 s sur 22 observations. Source : rapport historique FPT50_BASELINE.md.
- Render live confirmé eaef970e, main avant audit b3e18a0de ; 10527/10527 vecteurs, 6871 documents nationaux. PR 158 CI réussie non fusionnée ; PR 159 CI réussie, prévisualisation 47558562343 encore en cours, non fusionnée.
- Toutes les grandes briques existent : NLU, contexte, recherche hybride, validation, restitution documentaire, NLG, chronométrage. Ne pas les reconstruire. Le cas des aspects demandés limités à la première ligne est une piste de test NLU, pas un défaut d'impact prouvé.
- Priorité : recette appairée post-actualisation, puis isoler les options déjà activées, cibler les causes démontrées. Aucun nouveau développement transversal sans diagnostic. Maintenir corpus sans extension générale. Seuil utilisateur 80% objectif intermédiaire, seuil de livraison existant plus strict dans fpt_benchmark.py (93% exactitude, 95% pertinence, 98% appui, revue humaine).
- Aucun fichier de benchmark, contenu privé, identifiant de requête individuel ou secret publié dans le dépôt. Aucun changement de code applicatif, de base, de déploiement ou de forfait lors de cet audit.

## Décision de développement — abandon des deux pilotes NLI
- MiniLMv2-NLI et mDeBERTa : abandonnés sur décision du fondateur. Le script commun `scripts/phone_nli_understanding.py` est retiré de main (`c190546f`). Ne pas réintroduire ces modèles sans nouvelle décision.
- Conserver MiniLM multilingue d'embedding, Gemma et Solon dans leurs fonctions existantes. Le catalogue FPT expérimental et son évaluateur indépendant d'un modèle sont conservés, sans pilote NLI exécutable ni intégration en production.
- Les modèles téléchargés sur le téléphone ne sont pas supprimés par cette modification GitHub. Les commits historiques restent conservés.
- Correctif de lint E731 dans le benchmark Solon (`16621dea`) ; nouvelle CI à vérifier. Aucun déploiement nécessaire pour ce nettoyage.

## Phase prototype personnel — décision du 7 décembre 2026
- Jusqu'à commercialisation et serveur privé : seul le fondateur utilise Dikévia, y compris lors des démonstrations syndicales sur son téléphone. Reporter le dimensionnement commercial et la concurrence multi-utilisateurs ; ne pas supprimer authentification, isolation, contrôle documentaire, règles de preuve ou protections des données de tiers.
- Mode personnel : CI 5347 réussie ; Render staging gratuit, commit 7e52afcbc1b7dcc98aeec83931c1bd20776bde4a, déploiement dep-dcav0nbrjlhs73bdb16g live le 7 décembre à 00:32 (heure française). Activation par configuration privée liée à un identifiant fondateur exact. Worker Gemma protocole 3 à actualiser sur le téléphone. Aucun essai applicatif réel du nouveau parcours confirmé.
- Questions/jour du fondateur déjà illimitées via resolve_entitlements ; limite technique de débit maintenue. Android normal : lecture HTTP 75 s, serveur 65 s, travail 56 s. Ne pas augmenter le délai serveur au-delà de la marge client sans ajustement cohérent ; mesurer les étapes avant de décider. Limite de 500 caractères du circuit personnel et absence de reprise historique maintenues pour la première recette, compte tenu des bornes locales.
- Priorité : comparer les réponses et chronos du parcours personnel avec les résultats antérieurs sur cas anonymisés ; aucun nouveau modèle NLI, aucun coût. Le catalogue des 64 mécanismes n'est pas encore branché à MiniLM.
