# Benchmark documentaire préliminaire — 100 questions FPT

**Date :** 1er décembre 2026  
**Dépôt :** dikevia/Dikevia (`main`)  
**Base :** branche Neon d'ingestion/test `br-billowing-haze-bd5a1cns`  
**Portée :** recherche textuelle PostgreSQL uniquement. **Aucune réponse de Juris, synthèse IA, recherche vectorielle, vérification PISTE ou consultation de dossier individuel n'est mesurée par ce tableau.**

## Résultats

- Questions du référentiel : **100**
- Au moins un passage sans exclusion de mots (AND / `websearch_to_tsquery`) : **18/100**
- Au moins un passage en correspondance élargie (OR de lexèmes) : **100/100**
- Au moins un passage CGFP dans la recherche élargie : **100/100**
- **Fiabilité juridique de Juris : non mesurée.** Trouver un passage, y compris dans le CGFP, n'établit ni sa pertinence, ni sa temporalité, ni sa citation dans une réponse.
- Les comptes de passages sont plafonnés à 15 (strict) et 20 (élargi) pour protéger Neon : ils ne représentent pas la totalité du corpus.
- Les PDF réservés au test fondateur ont été exclus du test général ; les passages CGFP sont interrogés séparément.

## Détail par question

| ID | Question de référence | Passages stricts (≤15) | Passages élargis (≤20) | Passages CGFP élargis (≤20) |
|---|---|---:|---:|---:|
| FPT-001 | Mon employeur peut-il refuser de payer mes heures supplémentaires alors que mon responsable me les a demandées ? | 0 | 20 | 20 |
| FPT-002 | Je suis à temps partiel : comment sont décomptées les heures effectuées au-delà de mon horaire ? | 0 | 20 | 20 |
| FPT-003 | Puis-je récupérer mes heures supplémentaires plutôt que demander leur indemnisation ? | 0 | 20 | 20 |
| FPT-004 | Les heures supplémentaires effectuées un dimanche sont-elles compensées différemment ? | 0 | 20 | 20 |
| FPT-005 | Mon chef me demande de rester après mon horaire sans validation écrite : que dois-je conserver comme preuve ? | 0 | 20 | 20 |
| FPT-006 | Un agent de catégorie A peut-il bénéficier d'IHTS ? | 0 | 20 | 20 |
| FPT-007 | Une collectivité peut-elle instaurer des heures supplémentaires sans délibération ? | 0 | 20 | 20 |
| FPT-008 | Comment sont traitées les heures supplémentaires d'un agent à temps non complet ? | 0 | 20 | 20 |
| FPT-009 | Mon compteur d'heures a été remis à zéro en fin d'année : est-ce légal ? | 0 | 20 | 20 |
| FPT-010 | Puis-je réclamer des heures supplémentaires réalisées il y a deux ans ? | 0 | 20 | 20 |
| FPT-011 | Mon supérieur peut-il refuser mes congés annuels alors que j'ai déjà réservé un voyage ? | 0 | 20 | 20 |
| FPT-012 | Puis-je reporter mes congés non pris après un arrêt maladie ? | 0 | 20 | 20 |
| FPT-013 | Que devient mon solde de congés si je quitte la collectivité ? | 3 | 20 | 20 |
| FPT-014 | Un jour férié pendant mes congés est-il décompté ? | 0 | 20 | 20 |
| FPT-015 | Mon employeur peut-il m'imposer des dates de congés ? | 0 | 20 | 20 |
| FPT-016 | Puis-je prendre un congé sans solde pour convenance personnelle ? | 0 | 20 | 20 |
| FPT-017 | Comment fonctionne le compte épargne-temps dans ma collectivité ? | 12 | 20 | 20 |
| FPT-018 | Un agent contractuel a-t-il les mêmes règles de congés qu'un fonctionnaire ? | 4 | 20 | 20 |
| FPT-019 | Puis-je être rappelé pendant mes congés annuels ? | 0 | 20 | 20 |
| FPT-020 | Mon employeur refuse de reporter mes congés après un congé maternité : quels recours ? | 2 | 20 | 20 |
| FPT-021 | Qui me rémunère pendant un congé de maladie ordinaire ? | 15 | 20 | 20 |
| FPT-022 | Puis-je être placé en congé de longue maladie pour cette pathologie ? | 0 | 20 | 20 |
| FPT-023 | Mon administration peut-elle demander le motif médical détaillé de mon arrêt ? | 0 | 20 | 20 |
| FPT-024 | Que faire si mon arrêt maladie n'a pas été transmis dans les délais ? | 3 | 20 | 20 |
| FPT-025 | Puis-je contester un avis du conseil médical ? | 0 | 20 | 20 |
| FPT-026 | Un accident survenu pendant le télétravail peut-il être reconnu comme accident de service ? | 0 | 20 | 20 |
| FPT-027 | Mon employeur peut-il me faire travailler pendant un arrêt maladie ? | 1 | 20 | 20 |
| FPT-028 | Quelle différence entre congé de maladie ordinaire et CITIS ? | 1 | 20 | 20 |
| FPT-029 | Un contractuel territorial bénéficie-t-il du maintien de traitement pendant un arrêt ? | 0 | 20 | 20 |
| FPT-030 | Puis-je reprendre à temps partiel thérapeutique après un arrêt ? | 0 | 20 | 20 |
| FPT-031 | Mon avancement d'échelon peut-il être retardé par mon employeur ? | 0 | 20 | 20 |
| FPT-032 | Puis-je contester mon compte rendu d'entretien professionnel ? | 0 | 20 | 20 |
| FPT-033 | Ma collectivité peut-elle supprimer mon régime indemnitaire ? | 0 | 20 | 20 |
| FPT-034 | Ai-je droit à la NBI si j'exerce les fonctions correspondantes ? | 0 | 20 | 20 |
| FPT-035 | Mon ancienneté dans le privé est-elle reprise lors de mon recrutement ? | 0 | 20 | 20 |
| FPT-036 | Puis-je demander une promotion interne sans être proposé par ma collectivité ? | 0 | 20 | 20 |
| FPT-037 | Une baisse de primes peut-elle accompagner un changement d'affectation ? | 0 | 20 | 20 |
| FPT-038 | Comment contester un refus de titularisation en fin de stage ? | 1 | 20 | 20 |
| FPT-039 | Mon employeur peut-il modifier mes missions sans changer mon grade ? | 0 | 20 | 20 |
| FPT-040 | Puis-je cumuler deux emplois publics à temps non complet ? | 0 | 20 | 20 |
| FPT-041 | Je suis convoqué à un entretien disciplinaire : quels documents puis-je consulter ? | 0 | 20 | 20 |
| FPT-042 | Une sanction peut-elle être prise sans que j'aie été entendu ? | 0 | 20 | 20 |
| FPT-043 | Puis-je être assisté par un représentant syndical lors d'une procédure disciplinaire ? | 0 | 20 | 20 |
| FPT-044 | Combien de temps l'administration peut-elle conserver une sanction dans mon dossier ? | 0 | 20 | 20 |
| FPT-045 | Puis-je contester une exclusion temporaire de fonctions ? | 0 | 20 | 20 |
| FPT-046 | Mon supérieur peut-il me sanctionner pour avoir refusé un ordre illégal ? | 0 | 20 | 20 |
| FPT-047 | Une suspension de fonctions signifie-t-elle que je suis déjà sanctionné ? | 0 | 20 | 20 |
| FPT-048 | Puis-je consulter les témoignages utilisés contre moi ? | 0 | 20 | 20 |
| FPT-049 | Une sanction peut-elle être prononcée pour des faits commis hors service ? | 0 | 20 | 20 |
| FPT-050 | Que faire si la procédure disciplinaire ne respecte pas mes droits ? | 14 | 20 | 20 |
| FPT-051 | Un usager m'a menacé pendant mon service : puis-je demander la protection fonctionnelle ? | 0 | 20 | 20 |
| FPT-052 | La protection fonctionnelle couvre-t-elle les frais d'avocat ? | 0 | 20 | 20 |
| FPT-053 | Mon employeur peut-il refuser ma demande de protection fonctionnelle ? | 0 | 20 | 20 |
| FPT-054 | Je suis poursuivi pénalement pour des faits liés au service : qui me défend ? | 0 | 20 | 20 |
| FPT-055 | La collectivité doit-elle protéger un agent victime de harcèlement ? | 0 | 20 | 20 |
| FPT-056 | Puis-je obtenir réparation après une agression au travail ? | 0 | 20 | 20 |
| FPT-057 | Un élu m'a publiquement mis en cause : puis-je demander la protection fonctionnelle ? | 0 | 20 | 20 |
| FPT-058 | La protection fonctionnelle peut-elle être retirée après avoir été accordée ? | 0 | 20 | 20 |
| FPT-059 | Mon employeur doit-il engager une enquête après un signalement de harcèlement ? | 0 | 20 | 20 |
| FPT-060 | Puis-je demander la protection fonctionnelle pour des faits sur les réseaux sociaux ? | 0 | 20 | 20 |
| FPT-061 | Puis-je distribuer un tract syndical dans les locaux pendant mon temps de travail ? | 0 | 20 | 20 |
| FPT-062 | Combien d'heures de décharge d'activité de service puis-je obtenir ? | 0 | 20 | 20 |
| FPT-063 | Mon autorité territoriale peut-elle refuser une autorisation spéciale d'absence syndicale ? | 0 | 20 | 20 |
| FPT-064 | Puis-je participer à une réunion syndicale pendant mes heures de service ? | 0 | 20 | 20 |
| FPT-065 | Un agent contractuel peut-il exercer un mandat syndical ? | 0 | 20 | 20 |
| FPT-066 | La collectivité doit-elle fournir un local au syndicat ? | 0 | 20 | 20 |
| FPT-067 | Puis-je utiliser ma messagerie professionnelle pour une communication syndicale ? | 0 | 20 | 20 |
| FPT-068 | Mon employeur peut-il connaître mon appartenance syndicale ? | 0 | 20 | 20 |
| FPT-069 | Comment contester une entrave à l'exercice du droit syndical ? | 0 | 20 | 20 |
| FPT-070 | Une ASA syndicale peut-elle être refusée pour nécessité de service ? | 0 | 20 | 20 |
| FPT-071 | Dans quels cas un projet doit-il être présenté au comité social territorial ? | 0 | 20 | 20 |
| FPT-072 | Le CST doit-il être consulté avant une réorganisation des services ? | 0 | 20 | 20 |
| FPT-073 | Que peut faire un représentant si les documents sont transmis trop tard avant le CST ? | 0 | 20 | 20 |
| FPT-074 | La formation spécialisée peut-elle demander une enquête après un accident grave ? | 0 | 20 | 20 |
| FPT-075 | Un avis défavorable du CST bloque-t-il une décision de la collectivité ? | 0 | 20 | 20 |
| FPT-076 | Qui fixe l'ordre du jour du CST ? | 3 | 20 | 20 |
| FPT-077 | Les suppléants peuvent-ils assister aux séances du CST ? | 0 | 20 | 20 |
| FPT-078 | Comment inscrire une question à l'ordre du jour du CST ? | 0 | 20 | 20 |
| FPT-079 | Que faire si l'administration ne met pas en œuvre un avis ou engagement du CST ? | 0 | 20 | 20 |
| FPT-080 | Une formation spécialisée est-elle obligatoire dans toutes les collectivités ? | 0 | 20 | 20 |
| FPT-081 | Mon employeur peut-il supprimer mon télétravail du jour au lendemain ? | 0 | 20 | 20 |
| FPT-082 | Puis-je demander le télétravail pour raison médicale ? | 0 | 20 | 20 |
| FPT-083 | Qui fournit le matériel nécessaire au télétravail ? | 3 | 20 | 20 |
| FPT-084 | Un accident à domicile pendant le télétravail est-il présumé imputable au service ? | 0 | 20 | 20 |
| FPT-085 | Puis-je refuser un poste si les conditions de sécurité sont dangereuses ? | 0 | 20 | 20 |
| FPT-086 | Comment signaler un danger grave et imminent dans ma collectivité ? | 0 | 20 | 20 |
| FPT-087 | Mon employeur doit-il adapter mon poste après une préconisation médicale ? | 0 | 20 | 20 |
| FPT-088 | Puis-je être sanctionné après avoir signalé des risques psychosociaux ? | 0 | 20 | 20 |
| FPT-089 | La collectivité doit-elle établir un document unique d'évaluation des risques ? | 0 | 20 | 20 |
| FPT-090 | Qui peut consulter le document unique dans la collectivité ? | 3 | 20 | 20 |
| FPT-091 | Puis-je refuser une mutation dans l'intérêt du service ? | 0 | 20 | 20 |
| FPT-092 | Que se passe-t-il si je refuse un changement d'affectation ? | 1 | 20 | 20 |
| FPT-093 | Puis-je demander une disponibilité pour suivre mon conjoint ? | 0 | 20 | 20 |
| FPT-094 | Quels sont mes droits si mon poste est supprimé ? | 6 | 20 | 20 |
| FPT-095 | Un contractuel peut-il bénéficier d'un CDI dans la fonction publique territoriale ? | 5 | 20 | 20 |
| FPT-096 | Puis-je cumuler une activité indépendante avec mon emploi territorial ? | 0 | 20 | 20 |
| FPT-097 | Que devient mon statut si je réussis un concours dans une autre collectivité ? | 0 | 20 | 20 |
| FPT-098 | Puis-je démissionner et revenir ensuite dans la fonction publique ? | 0 | 20 | 20 |
| FPT-099 | Un agent peut-il demander une rupture conventionnelle dans la FPT ? | 1 | 20 | 20 |
| FPT-100 | Quels recours si ma collectivité ne répond pas à ma demande administrative ? | 1 | 20 | 20 |

## Limites et prochaine étape

Un texte retrouvé par une requête OR très large peut être totalement hors sujet : ce rapport ne doit jamais être converti en score de précision juridique ni en promesse de fiabilité.

L'étape suivante est d'obtenir **100 véritables réponses authentifiées de l'API Juris**, puis de les noter sur les cinq dimensions du référentiel par rapport aux textes effectivement applicables à la date des faits, avec validation humaine. Le programme `scripts/run_authenticated_fpt_benchmark.py` est préparé pour cette collecte : il nécessite une session Auth0 autorisée, la sélection d'organisation et le respect des quotas. Il s'arrête sur 401/402/403/429 au lieu de multiplier les appels.
