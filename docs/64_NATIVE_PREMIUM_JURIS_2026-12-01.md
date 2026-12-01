# Dikévia — Juris natif premium (1er décembre 2026)

## État vérifié

- Branche de travail unique : `main` ; aucun nouveau service payant créé.
- UI native Jetpack Compose, éditions standard/admin, conservant Auth0 et le client API existant.
- Assemblages Android `standardDebug`, `adminDebug`, `standardRelease` et `adminRelease` passés dans le workflow « Android native build » du 1er décembre.
- Assemblages bêta standard/admin publiés par GitHub Actions et vérifiés.
- CI backend complète : 1 692 tests réussis au commit `8f593bdc`.
- Render a déployé le commit `8f593bdc` et confirmé `Live` ; journaux de démarrage : 5 222 documents, 8 802 passages/embeddings, dont 100 PDF privés.

## Intention visuelle et interaction

- Palette Juris : fond bleu-noir `#050B17`, cartes `#0D192B`, surfaces `#12233A`, bordures `#243E58`, accent `#59C8FF`, texte `#F0F7FF`.
- L'orbite animée est **conservée** ; le composant original `InteractiveJurisOrb` reste la seule implémentation de la sphère, avec shader AGSL et fallback.
- Accueil natif : en-tête compact, animation centrale et zone de saisie « capsule », qui reste accessible au-dessus du clavier.
- Conversation : messages défilants, réponses sélectionnables, copie, lecture vocale, export PDF, indicateur fondé sur l'état réel du traitement.
- Menu latéral : Juris, nouvelle discussion, défense individuelle, contexte, CST, CAP, CCP, F3SCT, historique et suppression avec confirmation. La défense individuelle prépare un **brouillon** dans la conversation Juris, pas un second moteur ou un module dossier déjà complet.
- Pièces jointes : jusqu'à 8 pièces, 60 Mo au total, 20 Mo par document non ZIP (ZIP : 60 Mo), signalement des échecs au lieu de les ignorer. Confirmation explicite avant transmission de documents à un service IA.
- Barres système Android adaptées au fond sombre sur l'édition standard native.

## Fichiers principaux

- `android/app/src/main/java/fr/dikevia/commercial/feature/home/PremiumJurisUi.kt`
- `android/app/src/main/java/fr/dikevia/commercial/feature/home/NativeHomeScreen.kt`
- `android/app/src/main/java/fr/dikevia/commercial/designsystem/JurisOrb.kt`
- `android/app/src/main/java/fr/dikevia/commercial/NativePreviewActivity.kt`
- `backend/tests/test_native_premium_juris_contract.py`

## Exploitation et limites (ne pas les déclarer résolues sans vérification)

1. **APK sur téléphone** : aucun déploiement GitHub/Render n'installe une APK sur l'appareil. Prévoir vérification de signature et test d'installation/mise à jour, puis connexion Auth0, en conditions réelles.
2. **Version release** : `ENABLE_NATIVE_PREVIEW` reste à `false` en release ; les APK bêta debug lancent l'interface native. Ne pas basculer le release sans valider le parcours authentifié et les modules d'administration.
3. **Instances** : la préparation et les dossiers fonctionnent via leurs callbacks existants ; les formulaires modaux hérités restent à harmoniser visuellement et à tester sur petits écrans.
4. **Défense individuelle** : l'entrée de navigation ouvre un brouillon Juris ; une gestion de dossier natif complète nécessite encore un parcours dédié, des autorisations et des tests.
5. **Fiabilité juridique** : les changements d'interface ne garantissent pas la justesse des analyses. Validation FPT, dates, autorités, citations et bench sur cas réels toujours requis.
6. **Protection des sources** : droits de redistribution commerciale des 100 PDF non déclarés comme vérifiés. Ne pas déverrouiller leur accès général ni ajouter les PDF à l'image Docker.
7. **Performance** : le backend journalise désormais `JURIS_TURN_DURATION` (sans données personnelles), mais aucune mesure de latence p95 satisfaisante ou de charge pilote n'est encore établie.
8. **Coût** : maintenir Render/Neon/GitHub sur les offres gratuites ; ne pas activer de services payants ou une facturation involontaire.

## Critères de recette avant ouverture du pilote

- Sur le téléphone bêta : login / reconnexion Auth0 ; création et réouverture de discussion ; question juridique simple et complexe ; citation affichant le texte et les pages exactes ; pièce jointe avec consentement ; dictée et lecture ; préparation CST/CAP/CCP/F3SCT ; export PDF.
- Contrôler contraste, affichage des longues réponses, clavier, lecteur d'écran, menu balayé et comportement sur écran compact.
- Confirmer l'isolation des documents privés et la base juridique active sur Render.
- Mesurer la latence et le taux de réponses sourcées avant d'étendre les accès.
