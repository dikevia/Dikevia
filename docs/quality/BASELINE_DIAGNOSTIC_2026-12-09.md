# Référence de diagnostic — 9 décembre 2026

Révision de référence fonctionnelle sur le téléphone : `4e5ae782c48caee0e013d7637f69087060e80f63`.
La CI technique est verte ; cette référence n'est pas une certification juridique ni un score de recette.

## Deux observations de la même question

Question de test : « Je suis fonctionnaire territorial titulaire. Mon employeur souhaite modifier mes horaires de travail sans consulter le CST. Quels sont mes droits et quels arguments mon syndicat peut-il opposer à l'administration ? »

| Indicateur | 8617610, requête 89406092 | 4e5ae78, requête 9198dfa0 |
|---|---:|---:|
| Neon, résultats dédupliqués | 60 | 60 |
| PISTE code / réglementaire / résultats CETAT | 1 / 4 / 0 | 3 / 9 / 10 |
| Échecs PISTE | 11 | 0 |
| Cross-encoder | timeout 3 s | 10 candidats, 7420 ms |
| Sources transmises | 11 | 12 |
| Propositions générées / validées sur preuve / soutenues après contrôle contradictoire | 2 / 1 / 1 | 3 / 3 / 1 |
| Temps (ms) | 40570 | 65055 |

Les réponses affichées citent respectivement le décret 2001-623 et le CGFP R253-7. Dans le deuxième essai, ces deux sources ont été transmises ensemble. Le CGFP L253-5 a été récupéré mais ne figure pas dans le payload final. Les deux propositions rejetées et leurs verdicts détaillés ne sont pas connus. Le blocage du pilote Groq est `fpt_national`, non une preuve d'indisponibilité du fournisseur. Les incidents DNS du premier essai ont coïncidé avec une coupure réseau signalée par le testeur.

Ces essais ne sont pas une ablation contrôlée : la disponibilité externe a varié. Ne pas attribuer tous les gains ou pertes au changement de version.

## Règles de comparaison

1. Geler les réglages de production pendant le diagnostic inverse. Les changements de traces ne doivent pas modifier les décisions.
2. Réutiliser `scripts/juris_oracle_diagnostic.py` pour le pilote de deux décisions judiciaires publiques. Il ne couvre pas encore l'articulation de plusieurs textes réglementaires et ne constitue pas un oracle humain validé.
3. Étendre le diagnostic avec des cas multi-sources vérifiés sur textes officiels, puis tester séparément des propositions fixes et la génération réelle. Conserver les propositions rejetées et leurs raisons dans des traces locales de tests publics uniquement. Ne pas journaliser les dossiers privés.
4. Comparer à entrées, paramètres, versions documentaires et modèles identiques, répéter les essais, distinguer échec fournisseur, rejet de preuve, rejet contradictoire et perte de couverture.
5. Mesurer les acquis sur un ensemble FPT représentatif ; une CI verte et un résultat partiel ne suffisent pas à une validation juridique. Le benchmark et sa revue humaine restent à effectuer.

Aucun changement des règles d'admissibilité n'est autorisé sur la seule base de ces deux observations.
