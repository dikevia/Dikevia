# Recette Corpus First sur Android

La recette utilise une session Auth0 normale dans l’application. Aucun jeton ni fichier de configuration ne doit être exporté. Chaque réponse se teste dans une conversation neuve, sans document privé joint.

## Rejeu court

1. Vérifier la révision backend affichée par l'application ou dans l'export.
2. Tester les cas FPT-001, FPT-003, FPT-008, FPT-010 et FPT-030 de l'écran Benchmark juridique FPT, ou recopier ces questions depuis le [jeu embarqué](../../android/app/src/main/assets/fpt_questions_100.json) dans des conversations séparées.
3. Pour chaque réponse, retenir le statut, le délai, les identifiants de sources officiels effectivement cités et la révision. Contrôler l'article, le versant, le statut de l'agent et la date d'application avant de noter la réponse. Une piste ou un extrait après abstention ne compte pas comme conclusion vérifiée.
4. Si l'accès benchmark est autorisé, ouvrir **Benchmark juridique FPT**, lancer une nouvelle campagne, puis utiliser **Arrêter après cette réponse** pour limiter la charge. L’application peut reprendre la campagne et exporter son JSON. Conserver l'export avant de lancer une autre campagne.
   Un export fondateur peut contenir des passages BIP affichés dans les réponses. Garder l’export brut sur l’appareil et transmettre uniquement les statistiques et les références publiques pour la recette.

Pour le classement des sources, réutiliser les questions CF20-10, CF20-15 et CF20-16 de [Corpus First 20](../../benchmark/corpus_first_20.json). Ce jeu est distinct du benchmark Android de 100 questions.

La disponibilité de PISTE se vérifie dans les traces corrélées par identifiant de requête. Une réponse contenant une référence locale ne prouve pas une panne PISTE. Une indisponibilité contrôlée se teste dans les tests automatisés, sans interrompre le service Render utilisé par les agents. Comparer à part la recette réelle et les scénarios simulés.
