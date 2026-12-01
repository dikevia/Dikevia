# Dikévia — audit transversal au 1er décembre 2026

**Périmètre :** dépôt `dikevia/Dikevia` sur `main`, API Render `dikevia-vector-beta-staging`, base Neon et applications Android. Constats vérifiés dans le code ou les systèmes ; ce document n'est pas une validation métier ou juridique des réponses.

## État constaté

- **Code et CI :** dernière exécution complète vérifiée au commit `987c93e` : 1 684 tests passés, aucun échec. Les builds Android debug et release sont également réussis (ce n'est pas une recette utilisateur). La branche de travail retenue est `main` ; de nombreuses branches historiques demeurent sur GitHub.
- **Service principal :** Render Free, Docker, déploiement manuel depuis `main`. Les logs de démarrage du 01/12/2026 prouvent que le runtime interroge un corpus de 5 222 documents, 8 802 passages, 8 802 vecteurs, dont 100 PDF du ZIP.
- **Neon :** la branche d'ingestion/test contient ces 5 222 documents ; la branche nommée `production` possède les tables légales, mais zéro document juridique. Il faut maintenir cette distinction.
- **Services historiques :** trois autres services Render Free non suspendus coexistent avec la cible : `dikevia-commercial-api-l2r8`, `dikevia-identity-l2r8` et `dikevia-chatbot-demo`. Les deux premiers suivent encore une ancienne branche fonctionnelle avec déploiement automatique. Aucun service n'a été arrêté.
- **Provenance et droits :** le ZIP de 100 PDF professionnels est publié dans un dépôt GitHub actuellement **public**. La politique de réutilisation commerciale reste `CONDITIONAL` / non autorisée ; les documents indexés sont réservés au test fondateur identifié par issuer + subject Auth0, et ne prouvent pas le droit positif.
- **Juris :** recherche PostgreSQL lexicale + vectorielle, sources CGFP/Service-Public/jurisprudence/guides, connecteur PISTE, qualification des faits, validation structurée des citations. Le corpus comprend 4 242 articles CGFP snapshot, 663 documents de jurisprudence administrative, 199 fiches Service-Public et 118 guides. Aucun décret autonome importé depuis PISTE n'y apparaît, sans que cela exclue son interrogation à la demande. Les passages PDF retenus sont désormais reliés aux numéros de page pour les réponses et le client Android natif. La CI prouve des contrats techniques, pas l'exactitude de toutes les réponses en conditions réelles.
- **Mobile :** Android `debug` lance Jetpack Compose ; Android `release` démarre encore une WebView. Le client natif appelle `POST /api/v1/chat/ask` sur le service principal. Aucun projet iOS natif n'a été trouvé sur `main`.
- **Pilote :** le journal du service Render confirme `BETA_MAX_USERS=1`, `private_instance_mode=False`, `vector_search_enabled=True` et `billing_enabled=False`. Un pilote à 200 comptes ne peut pas être ouvert avec ce plafond ; sa levée doit être précédée d'une vérification des quotas IA et de la capacité réelle. Les métriques Render disponibles montrent environ 63 Mo de mémoire au repos sur 512 Mo alloués, mais aucune mesure exploitable de charge HTTP élevée.

## Actions prioritaires

### P0 — Prévention des incidents
1. Mettre le dépôt GitHub en privé et traiter la présence du ZIP dans l'historique Git (le retrait du seul fichier courant ne suffit pas à supprimer l'historique).
2. Faire l'inventaire d'usage des trois services Render historiques puis les désactiver avec validation explicite du propriétaire ; ne pas effacer prématurément une dépendance.
3. Vérifier le nombre de comptes autorisés par la configuration runtime, les abonnements syndicaux et le plafond bêta avant un pilote de centaines de comptes.
4. Garder la CI verte et la vérification Auth0/RLS comme conditions de déploiement.

### P1 — Qualité du moteur juridique
1. Préserver la distinction entre **droit normatif vérifié**, jurisprudence et **guides professionnels non normatifs**.
2. Citer les pages réellement sélectionnées dans les PDF et les références officielles datées quand nécessaire.
3. Améliorer le rappel sur les formulations courantes, sans mélanger FPT, FPE et FPH, et vérifier la couverture de chaque sous-question.
4. Diagnostiquer les lenteurs/échecs d'une réponse par étape, sans sacrifier les vérifications ni ajouter de fournisseur payant.

### P2 — Produit et distribution
1. Tester authentification, session, réponse sourcée, documents et modules d'instances dans l'APK Android `debug` sur appareil réel.
2. Ne basculer `release` en Compose qu'après cette recette.
3. Concevoir le socle iOS natif et poursuivre l'unification des parcours standard/admin.
4. Actualiser les documents d'état plus anciens qui ne décrivent plus les nombres de sources ni la CI.

**Non vérifié :** recette d'un échange Auth0 réel depuis un téléphone ; droits commerciaux des PDF ; qualité juridique effective des réponses en pilote ; capacité à recevoir des centaines de requêtes simultanées ; fonctionnement d'une application iOS native. **Aucune activation commerciale, suppression de service, création de branche ou ressource payante n'a été effectuée.**
