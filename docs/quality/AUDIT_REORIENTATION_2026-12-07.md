# Réorientation métier de Juris — intégration adaptée de l'audit indépendant

Date : 7 décembre 2026. Base de comparaison : commit `6a2b6ecad9b2d8088aebb8d64f0c8ace28d0c892` (CI verte). Le kit de Claude visait `ee636f02` ; son patch n'a pas été appliqué à l'identique. Révision inspectée après adaptation : `ae09cd431045c8e587cea1e4c18c2a9b05610ccb`. Branche unique de travail : main.

## État des lieux C1–C9

| Constat | État après adaptation | Fichier / point d'entrée |
|---|---|---|
| C1 : plan sémantique qui écarte les axes | Parcours simplifié déjà présent. Repli optionnel si aucun plan modèle ou axes ciblés existants. | config.py:65–72, orchestrator.py:3452 |
| C2 : vecteur brut seul | Hybride ordinaire déjà présent ; jobs lexicaux optionnels en mode sémantique. Les reformulations restent lexicales : pas de faux vecteur réutilisé. | orchestrator.py:3650 |
| C3 : moyenne des segments | Confirmée dans generate_legal_embeddings.py. Expérience bornée en lecture seule, sans migration ni remplacement. | scripts/audit_segment_embeddings.py:27,71,97 |
| C4 : autonomie sans Gemini | Repli littéral et temporel existants conservés, rendu structuré optionnel. Ne change pas l'admission des preuves. | orchestrator.py:844,5998 ; documentary_fallback.py:23 |
| C5 : Gemma jeté en mode sémantique | Parcours simple écarte déjà l'activation automatique ; ablation à faire avant réactivation. | config.py:65 ; orchestrator.py, LegalOrchestrator.ask |
| C6 : travailleurs téléphone | Aucun nouveau modèle ni changement de worker. Mesure PSS et latence avant toute réintroduction. | scripts/phone_router_workers.py |
| C7 : règles par cas | Observations structurées littérales, sujet et période explicite lorsqu'elle est rattachée au tiers. Pas de nouvelle exclusion automatique. | case_facts.py:39 ; orchestrator.py:3211,5090 |
| C8 : mesure métier | 100 cas synthétiques réservés, grille de revue et métrique cumulative. Oracle humain et exécutions manquants : aucun pourcentage de qualité. | juris_holdout_v1.json ; scripts/fpt_benchmark.py:284,317 |
| C9 : orchestrateur monolithique | Toujours présent ; extraction de fonctions pures testables amorcée. Refactorisation globale différée jusqu'à la recette avant/après. | orchestrator.py:2981 |

## Drapeaux

Les six nouveaux drapeaux sont tous **false** par défaut. Ils sont documentés dans deploy/.env.example (documentation, pas configuration d'un service). Le mode simple demeure true par défaut. Activer une seule expérience à la fois après gel de la référence et accord du fondateur. Le filtre institutionnel ne fait que journaliser les identifiants publics des candidats observés ; il ne retire ni ne rétrograde aucune source. Ne pas enregistrer les questions ni les extraits privés en télémétrie.

- JURIS_SEMANTIC_DEGRADES_TO_DETERMINISTIC
- JURIS_HYBRID_WITH_SEMANTIC_PLAN
- JURIS_STRUCTURED_CASE_FACTS_ENABLED
- JURIS_INSTITUTIONAL_SCOPE_OBSERVATION_ENABLED
- JURIS_STRUCTURED_DOCUMENTARY_FALLBACK_ENABLED
- JURIS_MECHANISM_CARDS_ENABLED

Les observations de faits ne démontrent ni les faits ni le droit ; les négations de sujet/période ambigus restent à qualifier. Les fiches ne sont ni des preuves ni des conclusions. Elles requièrent un validateur, une version non expirée, un vecteur MiniLM compatible, et toutes les versions de sources officielles confirmées et affichées dans la réponse documentaire. Une seule fiche pilote est livrée, non validée, sans vecteur ni référence certifiée. Aucun calcul juridique de délai activé.

## Référence avant/après

Staging observé avant cette adaptation : `dd6cd74a13a84e4fe6e222e2bc1e3246e566fc51`. Ne pas déployer cette adaptation avant décision du fondateur. Figer la révision backend, le modèle, le mode de recherche, l'empreinte du jeu, le corpus et ses dates, la version du client, les conditions froid/chaud et les quotas. Ne pas comparer des taux de statuts logiciels comme des taux de justesse.

`juris_holdout_v1.json` contient 100 questions synthétiques (10 familles de 10), distinctes textuellement des questions des fichiers fpt_chatbot_eval_v1 et juris_unseen_eval_v1. Ce jeu n'est ni un corpus de recherche ni un jeu de correction : ne pas y adapter les règles, prompts ou détecteurs. L'oracle est vide ; le référent doit le construire AVANT exécution. Pour chaque cas : mécanismes attendus, réponse de référence, dates d'applicabilité et références exactes (source_type, source_id, source_version_id, applicable_as_of), oracle_reviewed_by, expected_mechanisms, gold_answer_status. Mettre gold_answers=HUMAN_VALIDATED dans release_gate uniquement après revue effective de tous les cas.

Utiliser les collecteurs et outils existants :

```bash
python scripts/fpt_benchmark.py validate --dataset docs/quality/juris_holdout_v1.json
python scripts/fpt_benchmark.py prepare-review --dataset docs/quality/juris_holdout_v1.json --responses baseline.json --out baseline_review.json
python scripts/fpt_benchmark.py score --dataset docs/quality/juris_holdout_v1.json --responses baseline.json --reviews baseline_review.json --out baseline_score.json
```

Le collecteur authentifié accepte --dataset et exige la révision exacte. Ne pas exporter de secrets ni lancer 100 requêtes distantes sans accord sur le quota. Remplir reviewer, exploitable_checks (mechanism, applicable_source, no_material_error, calibration, practical_step), assertions_present, abstention (NONE/JUSTIFIED/UNJUSTIFIED) en plus de la grille existante. Le taux exploitable et la fiabilité des affirmations restent null tant que l'oracle et les 100 revues ne sont pas complets. La présence d'un passage, les statuts de Juris et la CI ne démontrent pas la justesse. Pour le rappel de récupération, conserver l'audit existant et fournir des jugements humains par identité documentaire.

## Expérience vectorielle P1 : sans stockage additionnel

Le script scripts/audit_segment_embeddings.py compare, sur le même échantillon de 1 à 500 chunks publics CODE/DECREE :
1. le vecteur moyen actuel ;
2. le maximum des similarités sur segments de 500 caractères / chevauchement 60 ;
3. le même segment préfixé par le titre.

Les offsets sont des positions de caractères dans le chunk original ; normalisation uniquement pour l'embedding. Filtre explicite private_test_only sur document ET version ; rôle ingestion, marqueur staging, registre vérifié, texte authentifié par hash et transaction read-only. Aucun document privé, aucun texte du corpus dans le rapport. Pas de modèle en dry-run, pas d'écriture même en mode --run. Chaque source n'occupe qu'une place. Le rapport indique la couverture des références attendues dans l'échantillon ; le rappel calculé est limité à cet échantillon. Aucune conclusion de gain sans jugements humains.

```bash
PYTHONPATH=backend:scripts python scripts/audit_segment_embeddings.py --as-of 2026-12-07 --max-chunks 100
# Après accord : ajouter --run et --judgments /chemin/prive/jugements.json
```

Sondage SQL agrégé du 7 décembre, sans écriture : 100 chunks éligibles (17 CODE, 83 DECREE), 46 980 caractères au total. Estimation par longueur de 150 à 183 segments (bornes approximatives, pas le comptage du script), soit 230 400 à 281 088 octets de payload float32, hors index et métadonnées. Cette sélection n'est pas représentative des décisions longues. Aucune table 042 créée ; une future migration ne sera proposée qu'après gain démontré et vérification de la capacité Neon. Si nécessaire, table expérimentale avec chunk_id, offsets, hash du contenu et version du modèle ; RLS forcée, mêmes contrôles de registre et de confidentialité que legal_version_citations, droits d'ingestion seulement avant qualification. Pas de duplication de texte.

## Dossiers syndicaux : proposition, pas une réécriture

L'existant examiné : dossiers.py construit un brouillon fidèle à la conversation, avec questions, chronologie, analyses, références et points à vérifier ; dossier_pdf.py produit l'export ; personal_documents.py traite les pièces personnelles avec contrôle d'accès ; instances.py fournit des préparations CST/FS/CAP/CCP et leurs axes ; migration 013 isole les dossiers par organisation, propriétaire et conversation avec RLS forcée.

Conserver cette chaîne. Proposer une version de schéma évolutive, sans modifier les données ni l'interface avant validation :
- Fiche d'accueil : déclarations distinctes des faits prouvés, identité du demandeur/tiers, périodes, statut et employeur, pièces manquantes.
- Qualification candidate : mécanismes et exclusions conditionnelles, sources de version exactes, éléments à établir.
- Échéances : moteur déterministe à définir seulement après vérification de la règle et du point de départ dans le corpus ; distinguer jours francs, calendrier, voies et délais, recours interruptifs et exceptions. Aucune simple addition de mois ne constitue un calcul de délai légal.
- Défense et accompagnement : moyens possibles, preuves, demandes de pièces, démarches et brouillons relus par le représentant.
- Dossiers collectifs : réutiliser les fonctions instances existantes ; ne pas mêler dossiers individuels et accès collectif.

## État des validations

Les tests test_audit_reorientation.py et test_audit_holdout_segments.py couvrent les nouvelles fonctions et les modes de récupération simulés sans fournisseur ; CI complète requise. L'expérimentation vectorielle locale avec FastEmbed, la recette Android authentifiée, l'oracle humain, la calibration MiniLM des fiches et le calcul des délais n'ont pas été exécutés/validés dans ce lot. Aucun déploiement, aucune modification d'Auth0, Render, Neon ou de l'index existant. Pas de gain juridique chiffré.
