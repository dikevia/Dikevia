# Recette indépendante Gemini — 30 cas FPT

Questions verbatim du référentiel fourni le 12 décembre 2026 ; attentes résumées dans un fichier séparé et **non validées juridiquement**. Les critères et références sont provisoires. Ne pas présenter une concordance avec Gemini comme une preuve du droit. L'échantillon ne constitue pas un holdout strict : des thèmes sont déjà connus du développement.

## Collecte locale (une seule instance S24)
Utiliser une session Auth0 explicitement autorisée, avec les trois variables d'environnement DIKEVIA_BENCHMARK_ACCESS_TOKEN, DIKEVIA_BENCHMARK_ID_TOKEN, DIKEVIA_BENCHMARK_ORGANIZATION_ID. Ne jamais copier les jetons dans un chat ou dans Git. Depuis le dépôt mis à jour, saisir le SHA complet réellement servi par /ready :

```bash
umask 077
mkdir -p "$HOME/.dikevia/recette-gemini"
python3 scripts/run_authenticated_fpt_benchmark.py \
  --api http://127.0.0.1:18000 --expected-revision SHA_COMPLET_DEPLOYE \
  --dataset docs/quality/gemini_fpt_30_questions_v1.json \
  --reference docs/quality/gemini_fpt_30_reference_v1.json \
  --out "$HOME/.dikevia/recette-gemini/responses.jsonl" \
  --review-out "$HOME/.dikevia/recette-gemini/review.json" \
  --max-requests 15 --delay-seconds 8
```

Le collecteur conserve les réponses, sources, statuts, identifiants de requête, temps et SHA ; il reprend les cas manquants de la même révision. Arrêt sur refus d'authentification, quota, erreur serveur ou source privée. La grille est reconstruite automatiquement après chaque invocation terminée normalement, même partielle. Ne pas écraser une grille annotée : choisir un autre chemin. Les questions seules sont envoyées à Juris. Aucune donnée privée de dossier ne doit être partagée. Aucune note juridique n'est calculée sans contrôle indépendant. La collecte HTTP ne fournit pas d'embedding Android : vérifier le mode de recherche réel et ne pas assimiler cette mesure à la recette Android native. Le Recall@10 exige les traces des résultats initiaux et des dispositions de référence validées ; les seules sources finales ne suffisent pas.

Les 30 questions peuvent être collectées en plusieurs sessions en respectant les quotas et la même configuration. Changer de fichier de sortie pour une nouvelle révision ou configuration. Aucun nouveau fournisseur ni appel de jugement automatique payant.
