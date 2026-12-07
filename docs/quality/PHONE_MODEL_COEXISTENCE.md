# Recette S24 : Gemma Q3 et Solon

Les sondes ci-dessous ne font pas tourner le moteur Juris local. Elles ne
changent ni le mode de l'APK ni la configuration Render. Garder Solon en
fonctionnement pendant l'essai. Ne pas relancer une deuxième sonde Gemma si
celle déjà fournie est en cours.

Dans Termux, la sonde `scripts/phone_gemma_q3_coexist.py` utilise le GGUF Q3
déjà présent dans `~/models`, ou un chemin explicite via `--model`. Elle
exige 2 500 Mio disponibles avant le démarrage et le port Gemma 8766 libre.
Elle ne contacte pas Render, ne télécharge rien, lance la génération sur
une question publique et arrête uniquement son propre serveur Gemma.
`GEMMA_Q3_COMPLETED COLD` et `WARM` confirment deux générations locales
avec relevés de mémoire à la fin de chaque génération, pas un minimum de RAM.

Le worker `scripts/phone_qwen_planner.py` peut démarrer en présence de Solon
et de Gemma uniquement si son propre port 8767 est libre et si les 2 600 Mio
prévus sont encore disponibles. En dessous : conserver les processus
existants, ne pas forcer. Le comparateur expérimental séquentiel conserve
ses trois ports libres obligatoires.

## Recette fonctionnelle avant démonstration

1. Vérifier la révision, le mode de l'orchestrateur et la connexion des
   modèles. `orchestrator=RENDER` ou `local_models=NOT_CONNECTED` n'est
   pas la preuve d'une réponse produite localement.
2. Sur un seul cas public FPT via l'APK, corréler une réponse au même
   identifiant de requête que les étapes locales Gemma et Solon. Mesurer
   disponibilité RAM minimum pendant le tour et latences froide et chaude.
   Un marqueur d'une sonde en ligne de commande ne valide pas cette étape.
3. Depuis le périmètre autorisé, retrouver un document déjà versé et le
   passage qui répond à la question. Vérifier qu'un compte sans autorisation
   ne reçoit ni extrait ni métadonnées. Ne pas exporter de pièce privée.
