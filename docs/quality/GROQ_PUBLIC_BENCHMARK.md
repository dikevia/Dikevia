# Groq — essai public fondateur (désactivé par défaut)

Le fournisseur primaire Gemini reste inchangé. Le repli GPT-OSS 120B est limité à la synthèse et au contrôle contradictoire, sur une question générale FPT isolée du fondateur, sans historique, pièces, collectivité ou données personnelles détectées. Seuls les types documentaires normatifs nationaux sont autorisés. Ce filtrage n'est pas une anonymisation : ne soumettre que des questions publiques de test. Vérifier les conditions de traitement des données et la disponibilité du modèle avant activation.

Dans le fichier d'environnement privé du backend, après avoir créé une clé sur https://console.groq.com/keys avec un compte gratuit non facturé :

    GROQ_PUBLIC_BENCHMARK_ENABLED=true
    GROQ_API_KEY=<clé privée>

Ne jamais placer la clé dans GitHub, l'APK, les logs ou un message. Redémarrer le backend pour charger l'environnement. Aucun abonnement ni dépassement payant n'est activé par ce code. Ne pas activer de facturation sur le compte Groq pendant la bêta.

Le quota utilisateur Dikévia est indépendant des quotas du fournisseur. Les limites Groq peuvent bloquer les gros prompts. Aucun extrait ni contrôle de citation n'est supprimé pour contourner ces limites ; le repli documentaire existant reste applicable. Mesurer latence, consommation et qualité avant toute extension à des données d'agents.
