# Corpus normatif LEGI du 4 décembre 2026

Le lot est extrait du [fonds officiel LEGI](https://echanges.dila.gouv.fr/OPENDATA/LEGI/). L’archive globale du 8 novembre a été lue intégralement, avec ses 29 mises à jour successives jusqu’à celle du 3 décembre. SHA-256 de l’archive globale `90c9dc4a0a362943eef055881f00a727ac5d5f08fb9b4ec472e9da6da572bda2`.

Le corpus stocke le texte de chaque version d’article, son identifiant officiel, sa filiation, ses renvois, ses dates, son URL et ses empreintes. La fin de validité exclusive publiée dans le XML est conservée. L’index utilise la borne inclusive équivalente. Les copies d’un même identifiant dont les XML divergent sont isolées. Pour le décret 2021-571, la divergence observée concernait notamment les états `ABROGE` et `ABROGE_DIFF`. Le lot écarte les versions correspondantes et ne conclut rien sur la portée du décret à partir de ces seules copies.

La sélection a utilisé des comptages de références dans le CGFP, le Guide de l’agent public, les fiches Service-Public et les collections institutionnelles autorisées, dont CDG, DGAFP, CNFPT et CIG. Pour le BIP, seuls des numéros et des comptages ont été extraits à l’intérieur de Neon. Aucun passage privé n’a été envoyé au modèle ni publié avec le lot.

## Couverture du lot

| Famille | Instruments | Versions | Principaux thèmes |
| --- | ---: | ---: | --- |
| Loi | 1 | 19 | Prescription des créances publiques |
| Décrets | 9 | 182 | IFSE, durée du travail, heures supplémentaires, NBI, congés et temps partiel thérapeutique |
| Arrêté | 1 | 5 | Liste des maladies ouvrant droit au congé de longue maladie |
| CGFP | 1 | 18 | Congé de maladie ordinaire, CITIS, temps partiel thérapeutique |
| **Total** | **12** | **224** | **Pilote, couverture partielle** |

Les 283 fragments MiniLM ont été calculés localement dans le même espace de 384 dimensions. Le décret 2020-592 ne fait pas partie du lot. Les versions mises à l’écart du décret 2021-571 ne peuvent servir au benchmark relatif aux instances. La présence d’un texte de référence, notamment d’un texte de l’État auquel renvoie le droit territorial, ne suffit pas à rendre une conclusion admissible pour la FPT.

## Rejeu et limites

Dans un test de la chaîne Juris avec PISTE indisponible simulé, la question sur la prescription d’une créance de rémunération contre une commune s’abstient sans preuve locale. Avec l’article 1 de la loi 68-1250 issu du XML réel, Juris utilise `LEGIARTI000006528553` et renvoie `PARTIELLEMENT_VERIFIE`. La génération et le contrôle contradictoire du modèle sont simulés. Le contrôle de citation et la qualification du versant s’exécutent dans le code normal.

L’éligibilité courante du lot est bornée à la date couverte par la vérification DILA du 4 décembre. Un nouvel import doit rafraîchir cette borne. L’absence de session Auth0 de recette empêche le rejeu réel sur téléphone et la mesure de justesse, de latences ou d’abstentions. Le [protocole Android](RECETTE_ANDROID_CORPUS_FIRST.md) réutilise le compte et l’application existants.

## Vérification après chargement

Neon confirme 224 versions et 283 fragments, tous dotés d'un vecteur lexical et d'un vecteur MiniLM. Toutes les empreintes des textes concordent. Les 8 802 vecteurs antérieurs et les 100 documents BIP privés sont toujours présents. Le pilote comporte 103 versions dont l'intervalle et le statut couvrent le 4 décembre, avant les contrôles de versant et de pertinence. Le contrôle des copies divergentes a isolé 105 identifiants.

Après l'import, le CNFPT remonte au rang 3 sur CF20-10. CDG59 reste dans les douze candidats hybrides, aux rangs 8 et 11 sur CF20-15 et CF20-16. Une disposition LEGI nouvellement importée apparaît aux rangs 2 et 3 de ces deux recherches. Pour le CGFP, la correction passe par les recherches exactes L823-1 à L823-3 sur les versions locales. La position du snapshot générique dans la liste brute reste un indicateur séparé.

Le moteur en production est [729d4a98](https://github.com/dikevia/Dikevia/commit/729d4a985f104a08b228558a138827a57eb60327). Sa [CI complète](https://github.com/dikevia/Dikevia/actions/runs/47289793406) a réussi 1 973 tests. [Render](https://dashboard.render.com/web/srv-dc1uv4l6e07s73eflsd0/deploys/dep-dc96psbrjlhs73be6fg0) a été contrôlé via [la révision servie](https://dikevia-vector-beta-staging.onrender.com/ready). Aucun forfait, service ni paramètre Auth0 n'a été changé.
