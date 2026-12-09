# Groq — essai public fondateur (désactivé par défaut)

L'essai public donne priorité à GPT-OSS 120B pour la synthèse et à Gemini pour la planification, la pertinence et le contrôle contradictoire. Les deux fournisseurs se suppléent dans le budget existant sur erreur transitoire. Le test reste limité aux questions générales FPT isolées du fondateur, sans historique, pièces, collectivité explicitement identifiée ni données personnelles détectées. Les deux sélecteurs d'employeur prédéfinis de l'interface ne bloquent plus à eux seuls une question nationale : en l'absence de référence locale explicite et de document local ou personnel, seule une qualification nationale minimisée est transmise. Les demandes réellement locales ou les libellés libres d'employeur restent exclus. Les textes nationaux et les décisions officielles intégrales vérifiées (dont Open Data Justice administrative) ainsi que les fiches publiques Service-Public vérifiées sont admissibles au routage. Les extraits BIP privés ne sont pas envoyés : leurs références officielles alimentent déjà la recherche commune et leur présence locale ne bloque plus le routage. Ce filtrage n'est pas une anonymisation : ne soumettre que des questions publiques de test. Vérifier les conditions de traitement des données et les droits de transmission avant toute extension.

Dans le fichier d'environnement privé du backend, après avoir créé une clé sur https://console.groq.com/keys avec un compte gratuit non facturé :

    GROQ_PUBLIC_BENCHMARK_ENABLED=true
    GROQ_API_KEY=<clé privée>

Ne jamais placer la clé dans GitHub, l'APK, les logs ou un message. Redémarrer le backend pour charger l'environnement. Aucun abonnement ni dépassement payant n'est activé par ce code. Ne pas activer de facturation sur le compte Groq pendant la bêta.

Le quota utilisateur Dikévia est indépendant des quotas du fournisseur. Les limites Groq peuvent bloquer les gros prompts. Aucun extrait ni contrôle de citation n'est supprimé pour contourner ces limites ; le repli documentaire existant reste applicable. Mesurer latence, consommation et qualité avant toute extension à des données d'agents.
