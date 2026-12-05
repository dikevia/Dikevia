# Assistants et modèles juridiques ouverts : décisions pour Juris

Comparaison ciblée au 5 décembre 2026. "Poids téléchargeables", "dépôt ouvert" et
"service d'inférence gratuit" ne sont pas synonymes. Le corpus FPT, PISTE et la
validation des citations restent les références ; aucune sortie d'un modèle
tiers ne vaut preuve. Les fichiers privés, dossiers individuels et données des
organisations ne sont pas des données d'essai.

## Candidats vérifiés

| Projet | Nature | Décision pour Dikévia |
|---|---|---|
| [Légitus 8B](https://huggingface.co/moncefem/legitus-instruct-v1) | Génération française, poids Apache-2.0, adaptés à LEGI | Candidat de comparaison hors ligne avec extraits officiels publics identiques. La fiche signale une évaluation réduite : aucune validation FPT et pas d'intégration Render Free. |
| [JuriBERT](https://huggingface.co/dascim/juribert-base) | Encodeur français, poids MIT, prédiction de mots masqués | À envisager pour une classification supervisée si le jeu FPT révèle un besoin persistant. Ni chatbot ni remplacement direct d'un encodeur de similarité. |
| [Solon Base](https://huggingface.co/OrdalieTech/Solon-embeddings-base-0.1) | Encodeur de similarité, poids MIT | Déjà expérimenté : un contraste de plus que MiniLM mais pic mémoire nettement supérieur. Ne pas déployer. |
| [multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small) | Encodeur généraliste multilingue, poids MIT | Test CPU supplémentaire sur le même jeu : pas de gain de classement par rapport à MiniLM sur ce jeu. Aucun changement de vecteurs. |
| [Saul 7B](https://huggingface.co/Equall/Saul-7B-Instruct-v1), [Aalap](https://huggingface.co/opennyaiorg/Aalap-Mistral-7B-v0.1-bf16), [DISC-LawLLM](https://github.com/FudanDISC/DISC-LawLLM) | Modèles juridiques centrés sur l'anglais, l'Inde et la Chine ; accès aux poids Aalap soumis à acceptation | Pas d'intégration des poids ni des règles juridiques. L'extraction du rôle des passages dans une décision d'[OpenNyAI](https://github.com/OpenNyAI/Opennyai) peut servir à évaluer le guidage jurisprudence déjà expérimenté dans Juris. |
| [Mike Workflows](https://github.com/Open-Legal-Products/mike-workflows) | Workflows MIT distincts de la [plateforme Mike AGPL](https://github.com/open-legal-products/mike) | Étudier des étapes et livrables explicites, par demande. Tester les playbooks déjà présents sur la branche expérimentale au lieu d'introduire un second moteur ou d'importer des modèles de contrats étrangers. |
| [Juridix](https://github.com/Ktulu-Analog/Juridix), [Albert](https://github.com/etalab-ia/franceservices-backend) | Assistants/applications utilisant des sources officielles ; Juridix sous AGPL-3.0, Albert séparé de son [API à jeton](https://github.com/betagouv/doc.albert-api) | Comparer les méthodes de citation et de vérification des passages. Pas de copie de code AGPL ni de nouvel appel à une API externe. |
| [LegalBench-RAG](https://github.com/ZeroEntropy-AI/legalbenchrag) | Banc d'essai de recherche juridique, pas un modèle | Mesurer si le bon article **et le bon passage** sont retrouvés, séparément de la qualité de la réponse ; ne pas réutiliser ses sources comme droit FPT. |

## Expérience de recherche sémantique

Sur le [jeu public de 12 contrastes](https://github.com/dikevia/Dikevia/blob/cdf8142bf0d55f50457835b67442d54d9f0a5f5c/docs/quality/fpt_contrastive_v1.json),
le score est le nombre de cas où le passage pertinent est classé devant un
passage voisin. MiniLM 8/12 et Solon 9/12 sont les résultats historiques de la
[CI contrastive](https://github.com/dikevia/Dikevia/actions/runs/47580103975),
pas des mesures répétées dans cet environnement. E5-small QINT8 a obtenu 8/12
sur CPU, dont des inversions sur non-renouvellement, rupture anticipée, accident
de service et suspension. Révision E5 : `614241f622f53c4eeff9890bdc4f31cfecc418b3`,
fichier `onnx/model_qint8_avx512_vnni.onnx`, tokenizer de la même révision,
préfixes `query:` / `passage:`, moyenne des tokens hors padding, lots de 4,
deux threads, évaluateur de la branche contrastive. Pic RSS local : 545,5 Mio
(processus Python + ONNX + encodeur). Ni ce pic ni les scores ne prédisent
les performances du moteur complet sur Render ou Android. Aucun motif
d'abandonner MiniLM sur cet échantillon.

## Premier changement appliqué : distinguer la demande en cours de son contexte

Juris recevait la question complète, mais ne détectait les aspects demandés
(démarche, recours, délai, preuve…) que sur la première ligne. La question réelle
est désormais passée séparément de l'historique résolu au module existant :
les sous-questions écrites sur plusieurs lignes sont conservées sans transformer
un ancien tour ou un extrait cité en nouvelle demande. Une demande de délai ou
de démarche ne passe plus pour une définition seule. Pas de nouveau modèle,
de dépendance d'exécution ou de changement des règles d'admissibilité des sources.

La recette doit évaluer séparément l'intention, le passage officiel retrouvé,
la réponse à chacun des aspects et la gravité d'éventuelles erreurs. Rejouer
d'abord 20.json et 01.json à conditions comparables. Étoffer ensuite le lot
syndical : préparation du CST et de la formation spécialisée, CAP/CCP, accès au
dossier et assistance disciplinaire, délais/recours et pièces. Conserver les
abstentions justifiées et les questions ambiguës ; ne créditer une abstention
évitée que si la réponse répond réellement à la demande avec des sources qui
l'étayent. Pas de mise en production sur la seule foi de tests techniques.
