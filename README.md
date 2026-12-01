# Dikévia

Assistant juridique spécialisé dans la défense des agents de la fonction publique territoriale et l'accompagnement de l'action syndicale.

## Point d'entrée développeur

- [Guide de démarrage développeur](docs/00_DEVELOPMENT_START_HERE.md)
- [Audit transversal vérifié au 1er décembre 2026](docs/63_AUDIT_TRANSVERSAL_2026-12-01.md)
- [État consolidé historique au 27 novembre](docs/57_ETAT_CONSOLIDE_2026-11-27.md)
- [Index des documents historiques](docs/ARCHIVE_INDEX.md)

La seule branche de travail est `main`. Les développements utiles sont intégrés directement sur cette branche. Aucune branche parallèle, PR ou fusion globale d'anciennes branches.

## État du dépôt — 1er décembre 2026

- Dernier contrôle CI complet : [run 46638516236](https://github.com/dikevia/Dikevia/actions/runs/46638516236), **1 684 tests réussis et 0 échec**, au commit `987c93e`.
- Auth0 est le fournisseur d'identité runtime ; aucune dépendance Keycloak n'est requise pour le service principal actuel.
- Le journal Render du service principal prouve **5 222 documents, 8 802 passages, 8 802 vecteurs**, dont 100 PDF professionnels ajoutés au corpus privé de test fondateur. La justesse des réponses ne découle pas de ce volume.
- Le moteur combine la recherche locale et des connecteurs officiels, dont PISTE. Aucun corpus distinct de décrets Légifrance importés en permanence n'a été retrouvé dans la branche Neon examinée.
- Aucun paiement Dikévia activé (`billing_enabled=False` au runtime), mais les coûts et plafonds du fournisseur IA restent à vérifier avant un pilote étendu. Le plafond réel constaté au démarrage Render est `BETA_MAX_USERS=1`.
- Quatre services web Render Free non suspendus coexistent encore, dont trois historiques ; deux anciens services suivent toujours une ancienne branche avec déploiement automatique. Le service principal utilise `main` en déploiement manuel.
- Le dépôt est actuellement **public**, et le ZIP de PDF professionnels s'y trouve. Vérifier la réutilisation et la confidentialité avant toute exploitation commerciale.
- Android `debug` compile en Jetpack Compose ; Android `release` garde la WebView tant que la recette native sur appareils réels n'est pas réalisée. Aucun projet iOS natif n'a été repéré sur `main`.
- Aucune branche fonctionnelle, ressource payante ni service Render supplémentaire n'a été créé pendant l'audit.

## Architecture — sources de vérité

| Répertoire | Responsabilité |
|---|---|
| `backend/app/` | API FastAPI, authentification, autorisations, conversation, moteur juridique |
| `frontend/` | Interface web, styles et OIDC navigateur |
| `android/` | Applications mobiles standard et administration |
| `database/` | Schéma, migrations et droits PostgreSQL |
| `corpus_national/` | Référentiel juridique national |
| `deploy/` | Docker Compose, image et configuration d'exploitation |
| `scripts/` | Préparation locale, migrations, imports et audits |
| `docs/` | Documentation actuelle et archives documentaires signalées |
| `archive/legacy-root/` | Anciens fichiers racine conservés pour traçabilité ; non utilisés par le runtime et exclus du kit développeur |

Le Dockerfile racine lance `backend/app` via `uvicorn app.main:app`. Ne pas utiliser les anciens modules et scripts de `archive/legacy-root/` comme sources de code.

## Modèle fonctionnel actuel

- **Agent individuel** : chatbot juridique uniquement, limite commerciale de 5 questions par jour.
- **Abonnements syndicaux** : capacités de 5, 10 ou 15 accès ; accès aux fonctionnalités syndicales et aux modules CST, FS, CAP et CCP. Aucun quota commercial de questions n'est prévu pour ces offres.
- Les prix des abonnements syndicaux restent à définir. Aucun checkout ni paiement n'est actif.
- L'application Administration est séparée du parcours chatbot agent et sert au pilotage des organisations, membres, droits et services.

## Développement local

Le point d'entrée opérationnel est le guide [docs/00_DEVELOPMENT_START_HERE.md](docs/00_DEVELOPMENT_START_HERE.md). Les modèles `.env.example` et `.env.staging.example` n'embarquent pas de secrets Auth0 : renseigner une configuration autorisée avant d'attendre un parcours de connexion. Sans configuration Auth0, l'authentification échoue volontairement fermé.

Le Compose standard utilise `deploy/docker-compose.yml`. Keycloak n'est conservé que comme compatibilité historique optionnelle via le profil `legacy-keycloak` ; il ne fait pas partie du démarrage normal.

## Limites à ne pas masquer

- Le benchmark conversationnel et la validation métier restent à réaliser avec les développeurs.
- La minimisation des données personnelles n'est pas une anonymisation complète ; la conformité contractuelle du fournisseur IA et les garanties de traitement restent à finaliser.
- La politique de rétention/purge automatique et les documents RGPD associés restent incomplets.
- L'OCR des PDF numérisés n'est pas encore livré.
- Les qualifications CST/FS/CAP/CCP produisent des candidats et listes de contrôle ; le suivi durable complet des suites d'instances reste à développer.
- L'authentification Android doit encore être validée sur appareils réels.
- La production n'est pas alignée sur `main`. Aucun déploiement n'est inclus dans cette consolidation.

Pour les validations et priorités détaillées, se reporter au document consolidé ; ne pas déduire une certification de production du seul résultat CI.
