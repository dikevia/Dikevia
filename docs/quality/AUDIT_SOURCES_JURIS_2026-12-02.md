# Audit des sources de Juris du 2 décembre 2026

## Inventaire de la base utilisée par Render

Le relevé a été effectué en lecture seule sur `neondb`, branche
`dikevia-corpus-ingestion-test`. Il compte des passages FULL_TEXT. Chaque passage
possède une représentation lexicale et un embedding 384 dimensions. Aucun
document du corpus central ne manque de passage FULL_TEXT.

| Famille | Documents | Passages |
| --- | ---: | ---: |
| Snapshot CGFP | 4 242 | 4 252 |
| Jurisprudence publique | 663 | 2 314 |
| Service-Public.fr | 199 | 1 286 |
| Guides institutionnels et professionnels publics | 18 | 168 |
| Fiches CIG/BIP réservées | 100 | 782 |
| Total | 5 222 | 8 802 |

Les 663 décisions comprennent 157 décisions du Conseil d’État, 91 des cours
administratives d’appel et 415 des tribunaux administratifs. Les 18 guides publics
comprennent 1 document DGAFP, 1 CNFPT, 5 des centres de gestion 35, 59 et 69,
2 du CIG Petite Couronne et 9 des référentiels syndicaux intégrés.

Le corpus central ne contenait aucun texte LODA de loi ou de décret ni aucun autre
code national consolidé hors snapshot CGFP. Ces recherches dépendent de PISTE.
Le contrôle agrégé des tables locales ne relevait aucun document rattaché à une
collectivité dont le nom contient Saint-Étienne. Les documents personnels restent
hors de cet inventaire et relèvent des autorisations de l’utilisateur.

## Recherche et transmission

PISTE et l’index Neon démarrent en parallèle. L’orchestrateur attend leur jonction
avant de qualifier l’ensemble des sources. La recherche hybride fusionne les rangs
lexicaux et vectoriels par RRF, puis qualifie autorité, champ, date et intégrité.
Le snapshot CGFP reste une source documentaire datée. Les guides publics peuvent
éclairer le contexte et les métadonnées CETAT servent à découvrir les décisions.
Une référence ne peut fonder une proposition juridique qu’après admission et
validation.

Les consultations CODE et LODA distinguent un échec de transport complet d’une
recherche sans résultat. Les textes consultés avec succès restent disponibles
lorsqu’une consultation voisine échoue. La validation de génération est limitée aux
identifiants effectivement présents dans le message transmis au modèle. Les journaux
corrèlent les étapes de récupération, transmission et citation pour les références
publiques. Les références et le texte des documents privés sont exclus des traces.

L’audit public des guides et l’audit de classement excluent les fiches réservées.
Le test par famille utilise un titre public issu de l’index. La comparaison pilote
mesure les requêtes lexicale et hybride du backend, avant reranking et génération.

Sur le premier passage, les deux modes ont produit cinq résultats pour les 15
questions. Le test par titre a retrouvé le document attendu dans 6 familles sur
18. La recherche admet désormais les correspondances exactes de titre ou
d’identifiant dans le classement, après contrôle de la date et de la
restriction d’accès. La qualification juridique est effectuée en aval.

## Qualification en conditions réelles

Le workflow d’audit peut lancer des sondes indépendantes pour OAuth PISTE production,
CGFP, Code civil, loi et décret LODA, recherche et consultation CETAT. Il utilise
les secrets GitHub dédiés `PISTE_PRODUCTION_CLIENT_ID` et
`PISTE_PRODUCTION_CLIENT_SECRET`. En leur absence, le résultat consigne le blocage.
La configuration réellement chargée par Render est journalisée au démarrage sans
identifiants ni secrets.

La chaîne documentaire est couverte par les tests automatisés avec fournisseurs
simulés. La recette de génération et de citations sur le service exige une session
Auth0 autorisée. Les scores Recall@k et MRR@k exigent des jugements humains sur les
références, et la précision juridique exige une revue humaine des réponses réelles.
