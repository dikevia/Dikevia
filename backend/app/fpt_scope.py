"""Conservative public-service scope classifier for Légifrance regulatory hits.

A text is eligible for analysis only when its own content supports the selected
public-service branch (FPT, FPE or FPH), or an explicitly common rule. Ambiguous
records remain research leads rather than applicable-law evidence. This is a
relevance guard, not a legal applicability determination.
"""
from __future__ import annotations

import re
import unicodedata
from functools import cached_property
from typing import Any

from .config import settings
from .legal_topic_registry import DISABILITY_WORKPLACE_TOPIC
from .legal_corpus import is_verified_stored_normative_version


_FPT_MARKERS = (
    "fonction publique territoriale",
    "fonctionnaire territorial",
    "fonctionnaires territoriaux",
    "agent territorial",
    "agents territoriaux",
    "agent contractuel territorial",
    "agents contractuels territoriaux",
    "agents publics territoriaux",
    "collectivites territoriales",
    "collectivite territoriale",
    "centre national de la fonction publique territoriale",
    "cnfpt",
    "centres de gestion",
    "centre de gestion",
    "conseil superieur de la fonction publique territoriale",
    "communes et leurs etablissements publics",
    "departements et regions",
    "maires et presidents d etablissements publics",
    "decret 88-145", "decret n 88 145",
    "decret 87-602", "decret n 87 602",
    "decret 89-677", "decret n 89 677",
    "decret 91-298", "decret n 91 298",
)

_FPH_MARKERS = (
    "fonction publique hospitaliere",
    "etablissements publics de sante",
    "etablissement public de sante",
    "centres hospitaliers",
    "centre hospitalier",
    "agent hospitalier",
    "agents hospitaliers",
    "personnel hospitalier",
    "personnels hospitaliers",
    "agent contractuel hospitalier",
    "agents contractuels hospitaliers",
    "decret n 91 155",
    "decret 91 155",
    "loi n 86 33",
    "loi 86 33",
)

_FPE_MARKERS = (
    "fonction publique de l etat",
    "fonction publique d etat",
    "fonctionnaire de l etat",
    "fonctionnaires de l etat",
    "agent de l etat",
    "agents de l etat",
    "administration centrale",
    "administrations centrales",
    "service deconcentre de l etat",
    "services deconcentres de l etat",
    "agent contractuel de l etat",
    "agents contractuels de l etat",
    "decret n 86 83",
    "decret 86 83",
    "gendarmerie nationale",
    "police nationale",
)

# These words can occur as incidental context and do not establish a
# branch by themselves. They may contribute to an ambiguity check when a
# strong marker for another branch is also present.
_FPH_CONTEXT_MARKERS = (
    "personnels hospitaliers",
    "personnels medicaux",
    "directeur d hopital",
)
_FPE_CONTEXT_MARKERS = ("ministeres",)


_LOCAL_EMPLOYER_MARKERS = (
    "commune", "mairie", "centre communal d action sociale",
    "etablissement public de cooperation intercommunale", "epci",
    "metropole", "departement", "region",
)

_EMPLOYMENT_CONTEXT_MARKERS = (
    "agent public", "agents publics", "agent territorial", "agents territoriaux",
    "fonctionnaire", "fonctionnaires", "contractuel", "contractuels",
    "personnel communal", "personnels communaux", "personnel territorial",
    "mesure disciplinaire", "procedure disciplinaire", "recrutement",
    "remuneration", "contrat de travail", "licenciement", "sanction disciplinaire",
)

_GENERAL_MARKERS = (
    "code general de la fonction publique",
    "fonction publique",
    "agents publics",
    "fonctionnaires",
    "droits et obligations des fonctionnaires",
    "discipline des fonctionnaires",
    "protection fonctionnelle",
)

# These formulations explicitly establish a common scope across all three
# public-service branches. Generic references to "agents publics" alone do not.
_COMMON_PUBLIC_SERVICE_MARKERS = (
    "les trois versants de la fonction publique",
    "les trois fonctions publiques",
    "fonction publique de l etat territoriale et hospitaliere",
    "fonction publique de l etat territoriale et de l hospitaliere",
    "agents des trois versants",
    "agents des trois fonctions publiques",
)


_NON_ASCII_RUN = re.compile(r"[^\x00-\x7f]+")
_NON_ALPHANUMERIC_RUN = re.compile(r"[^a-z0-9]+")


def _fold(value: str) -> str:
    value = value.casefold()
    if not value.isascii():
        value = _NON_ASCII_RUN.sub(
            lambda match: "".join(char for char in match[0] if not unicodedata.combining(char)),
            unicodedata.normalize("NFKD", value),
        )
    return _NON_ALPHANUMERIC_RUN.sub(" ", value).strip()


def disciplinary_question_references_functionary(question: str, agent_status: str | None) -> bool:
    """A rule's named subject is not a declaration of the user's own status.

    Conservative retrieval hint only: accept an explicit territorial civil
    servant noun phrase, but not a mixed-status or negated declaration.
    """
    if agent_status not in {None, "", "NOT_SPECIFIED"}:
        return False
    text = _fold(str(question or ""))
    if re.search(r"\b(?:contractuel(?:le)?s?|stagiaires?|cdd|cdi|non|pas|sans statut)\b", text):
        # Negation of procedural facts (e.g. sans conseil, pas de plainte)
        # does not negate the named status. Only a negation linked to status
        # or competing statuses invalidates this routing hint.
        if re.search(r"\b(?:contractuel(?:le)?s?|stagiaires?|cdd|cdi|sans statut)\b", text):
            return False
        if re.search(r"\b(?:non|pas)(?:\s+(?:un|une|de|du|des))?\s+fonctionnaires?\b", text):
            return False
    return bool(re.search(
        r"\b(?:un|une|le|la|les|des|du)\s+fonctionnaires?\s+territoria(?:l|le|ux|les)\b", text,
    ))


def classify_public_service_scope(
    source: dict[str, Any], target_versant: str = "FPT",
    agent_status: str | None = None,
    agent_working_time_status: str | None = None,
    allow_general_framework_claims: bool = False,
    disciplinary_scope_enabled: bool = False,
    disciplinary_subject_functionary: bool = False,
) -> dict[str, Any]:
    """Return a conservative scope label and eligibility for the selected versant."""
    target_versant = str(target_versant or "FPT").upper()
    if target_versant not in {"FPT", "FPE", "FPH"}:
        target_versant = "FPT"
    title = str(source.get("title") or "")
    # Classify the same relevant passage that can support a claim, not an
    # entire instrument whose unrelated chapters may mention another versant.
    text = str(source.get("excerpt") or source.get("text") or source.get("full_text") or "")
    article_ref = _fold(str(source.get("article") or source.get("article_id") or ""))
    title_folded = _fold(title)
    # A military-only recruitment or training instrument is not civil-service
    # law, even when its profession or incidental employer terms match a query.
    # Do not exclude civil-service instruments merely mentioning military staff.
    if (
        title_folded.startswith(("arrete ", "decret ", "loi ", "ordonnance "))
        and re.search(r"\b(?:concours militaires?|recrutement (?:des |de )?militaires|ecole du personnel paramedical des armees)\b", title_folded)
        and not any(_fold(marker) in title_folded for marker in _FPT_MARKERS + _FPE_MARKERS + _FPH_MARKERS + _COMMON_PUBLIC_SERVICE_MARKERS)
    ):
        return {
            "scope": "OUT_OF_SCOPE_MILITARY",
            "evidence": ["Instrument de recrutement ou de formation exclusivement militaire"],
            "analysis_eligible": False,
            "claim_eligible": False,
        }
    normalized_agent_status = str(agent_status or "").upper()
    functionary_status_confirmed = normalized_agent_status in {
        "TITULAIRE_EXPLICIT", "STAGIAIRE_EXPLICIT",
        "FONCTIONNAIRE_STATUS_UNSPECIFIED",
    }
    contractual_status_confirmed = normalized_agent_status == "CONTRACTUEL_EXPLICIT"
    disciplinary_functionary = functionary_status_confirmed or (
        disciplinary_scope_enabled and disciplinary_subject_functionary
        and normalized_agent_status in {"", "NOT_SPECIFIED"}
    )
    stored_normative_version = is_verified_stored_normative_version(source)
    verified_cgfp_article = source.get("source_type") == "LEGIFRANCE_API" or (
        source.get("document_kind") == "CODE" and stored_normative_version
    )
    verified_legal_text = stored_normative_version or source.get("source_type") in {
        "LEGIFRANCE_API", "LEGIFRANCE_LODA",
    }
    if not article_ref and verified_cgfp_article and title_folded.startswith("code general de la fonction publique"):
        article_ref = _fold(str(source.get("official_number") or ""))

    # These narrowly identified CRPA provisions govern administrative decisions
    # across public employers. Do not equate any other code's L242-1 with CRPA.
    if title_folded.startswith("code des relations entre le public et l administration") and article_ref in {
        "l242 1", "l242 2", "l241 2",
    }:
        return {
            "scope": "COMMON_PUBLIC_SERVICE",
            "evidence": [
                "CRPA : régime général du retrait et de l'abrogation des décisions créatrices de droits",
                "Vérifier la nature de la décision, les exceptions et les règles spéciales avant toute conclusion individuelle",
            ],
            "analysis_eligible": True,
            "claim_eligible": verified_cgfp_article,
        }
    if title_folded.startswith("code general de la fonction publique") and article_ref in {"l522 24", "l522 28"}:
        return {
            "scope": "FPT",
            "evidence": ["CGFP : avancement de grade des fonctionnaires territoriaux ; vérifier la nature de l'acte et le statut"],
            "analysis_eligible": target_versant == "FPT",
            "claim_eligible": target_versant == "FPT" and verified_cgfp_article,
        }

    # Implementing decrees are not interchangeable between territorial
    # functionaries and contract agents. Keep them as contextual leads when
    # status is unknown, and only allow claims for the status they govern.
    functionary_only_decrees = (
        "decret n 87 602", "decret 87 602", "decret du 30 juillet 1987",
        "decret n 89 677", "decret 89 677", "decret du 18 septembre 1989",
        "decret n 2021 1462", "decret 2021 1462", "decret du 8 novembre 2021",
        "decret n 2026 705", "decret 2026 705",
    )
    if any(marker in title_folded for marker in functionary_only_decrees):
        return {
            "scope": "FPT",
            "evidence": [
                "Texte d'application propre aux fonctionnaires territoriaux",
                "Ne pas transposer aux agents contractuels ; statut de l'agent à vérifier",
            ],
            "analysis_eligible": target_versant == "FPT",
            "claim_eligible": (
                target_versant == "FPT" and verified_legal_text
                and (functionary_status_confirmed or allow_general_framework_claims
                     or (disciplinary_functionary and any(marker in title_folded for marker in (
                         "decret n 89 677", "decret 89 677", "decret du 18 septembre 1989",
                     ))))
            ),
        }

    if (
        "decret n 91 298" in title_folded
        or "decret 91 298" in title_folded
        or "decret du 20 mars 1991" in title_folded
    ):
        return {
            "scope": "FPT",
            "evidence": [
                "Décret n° 91-298 relatif aux fonctionnaires territoriaux nommés dans des emplois permanents à temps non complet",
                "Vérifier le statut de fonctionnaire et la situation explicite d'emploi à temps non complet",
            ],
            "analysis_eligible": target_versant == "FPT",
            "claim_eligible": (
                target_versant == "FPT"
                and verified_legal_text
                and (
                    (
                        functionary_status_confirmed
                        and str(agent_working_time_status or "").upper() == "NON_COMPLETE_EXPLICIT"
                    )
                    or allow_general_framework_claims
                )
            ),
        }

    if (
        "decret n 88 145" in title_folded
        or "decret 88 145" in title_folded
        or "decret du 15 fevrier 1988" in title_folded
    ):
        return {
            "scope": "FPT",
            "evidence": [
                "Décret n° 88-145 relatif aux agents contractuels de la fonction publique territoriale",
                "Ne pas transposer aux fonctionnaires titulaires ou stagiaires",
            ],
            "analysis_eligible": target_versant == "FPT",
            "claim_eligible": (
                target_versant == "FPT" and verified_legal_text
                and (contractual_status_confirmed or allow_general_framework_claims)
            ),
        }

    # These CGFP provisions expressly establish rights for all public agents.
    # Live articles and verified stored normative versions may support claims;
    # the bundled snapshot remains contextual and cannot certify current wording.
    common_cgfp_articles = {
        "l111 1": "Article L. 111-1 du CGFP : liberté d'opinion garantie aux agents publics",
        "l114 1": "Article L. 114-1 du CGFP : les agents publics exercent le droit de grève dans le cadre des lois qui le réglementent",
        "l133 1": "Article L. 133-1 du CGFP : protection des agents publics contre le harcèlement sexuel",
        "l133 2": "Article L. 133-2 du CGFP : protection des agents publics contre le harcèlement moral",
        "l134 5": "Article L. 134-5 du CGFP : protection fonctionnelle contre les attaques, sous les conditions du texte",
        "l134 6": "Article L. 134-6 du CGFP : mesures conservatoires en cas de risque manifeste d'atteinte grave à l'intégrité physique",
        "l137 1": "Article L. 137-1 du CGFP : composition du dossier individuel de l'agent public",
        "l137 4": "Article L. 137-4 du CGFP : droit d'accès de tout agent public à son dossier individuel",
    }
    if title_folded.startswith("code general de la fonction publique") and article_ref in common_cgfp_articles:
        return {
            "scope": "COMMON_PUBLIC_SERVICE",
            "evidence": [common_cgfp_articles[article_ref]],
            "analysis_eligible": True,
            "claim_eligible": verified_cgfp_article,
        }

    # CGFP chapter IV separates State indemnity provisions (L714-2 to
    # L714-3) from the territorial regime (Section 3, L714-4 to L714-13).
    # Article bodies such as L714-5 refer to State comparator services without
    # repeating the territorial scope, so classify them from their official
    # code location rather than incidental wording in the article text.
    if title_folded.startswith("code general de la fonction publique"):
        if article_ref in {"l714 2", "l714 3"}:
            return {
                "scope": "FPE",
                "evidence": [
                    f"Article {str(source.get('article') or article_ref).upper()} rattaché à la section 2 relative aux régimes indemnitaires de la fonction publique de l'État"
                ],
                "analysis_eligible": target_versant == "FPE",
                "claim_eligible": target_versant == "FPE" and verified_cgfp_article,
            }
        if article_ref in {f"l714 {number}" for number in range(4, 14)}:
            return {
                "scope": "FPT",
                "evidence": [
                    f"Article {str(source.get('article') or article_ref).upper()} rattaché à la section 3 relative aux régimes indemnitaires de la fonction publique territoriale"
                ],
                "analysis_eligible": target_versant == "FPT",
                "claim_eligible": target_versant == "FPT" and verified_cgfp_article,
            }

    # Official common provisions in CGFP Book V, Title III. Some article
    # bodies mention an exception specific to another versant (L533-1);
    # that does not make the entire article a rule of that versant alone.
    # This map changes scope classification, not dates, evidence or applicability.
    common_disciplinary_articles = {
        "l530 1": "responsabilité disciplinaire et articulation avec les peines pénales",
        "l531 1": "suspension conservatoire du fonctionnaire",
        "l532 5": "consultation du conseil de discipline et motivation",
        "l533 1": "échelle des sanctions disciplinaires ; le déplacement d'office mentionné au deuxième groupe concerne la FPE",
    }
    if (disciplinary_scope_enabled
            and title_folded.startswith("code general de la fonction publique")
            and article_ref in common_disciplinary_articles):
        return {
            "scope": "COMMON_PUBLIC_SERVICE",
            "evidence": [
                f"CGFP : {common_disciplinary_articles[article_ref]}",
                "Règle concernant les fonctionnaires ; respecter les exceptions propres au versant.",
            ],
            "analysis_eligible": True,
            "claim_eligible": verified_cgfp_article and disciplinary_functionary,
        }

    # These disciplinary guarantees concern fonctionnaires, not contract
    # agents. They become claim evidence only when the user's status is explicit.
    if title_folded.startswith("code general de la fonction publique") and article_ref == "l532 4":
        return {
            "scope": "COMMON_PUBLIC_SERVICE",
            "evidence": [
                "Article L. 532-4 du CGFP : communication du dossier et assistance du fonctionnaire poursuivi disciplinairement",
                "Règle réservée aux fonctionnaires : statut de l'agent à vérifier avant toute conclusion individuelle",
            ],
            "analysis_eligible": True,
            "claim_eligible": verified_cgfp_article and disciplinary_functionary,
        }

    # Article L. 532-9 concerns the referral to the disciplinary board by
    # the territorial authority and is therefore a specific FPT provision.
    if title_folded.startswith("code general de la fonction publique") and article_ref == "l532 9":
        return {
            "scope": "FPT",
            "evidence": [
                "Article L. 532-9 du CGFP : saisine du conseil de discipline par l'autorité territoriale au moyen d'un rapport précisant les faits reprochés et leurs circonstances",
                "Disposition relative aux fonctionnaires : statut de l'agent à vérifier avant toute conclusion individuelle",
            ],
            "analysis_eligible": target_versant == "FPT",
            "claim_eligible": target_versant == "FPT" and verified_cgfp_article and disciplinary_functionary,
        }

    # The CGFP chapter L823-1 to L823-6 states the common statutory TPT
    # framework for civil servants. Only a live Légifrance article may ground
    # a claim; a bundled snapshot remains contextual and cannot certify the
    # current wording. Branch-specific implementing rules must still be checked.
    if (
        title_folded.startswith("code general de la fonction publique")
        and article_ref in {f"l823 {number}" for number in range(1, 7)}
    ):
        return {
            "scope": "COMMON_PUBLIC_SERVICE",
            "evidence": [
                f"Article {article_ref.upper()} du CGFP : disposition statutaire relative au TPT des fonctionnaires",
                "Le statut de l'agent doit être vérifié : ces articles ne suffisent pas à établir le régime d'un agent contractuel",
                "Pour les emplois à temps non complet, vérifier les articles 34-1 et 35 du décret n° 91-298 : régime spécifique de TPT et exclusion des articles L. 823-1 à L. 823-6 du CGFP",
            ],
            "analysis_eligible": True,
            "claim_eligible": (
                verified_cgfp_article
                and (
                    (
                        functionary_status_confirmed
                        and str(agent_working_time_status or "").upper() == "FULL_TIME_EXPLICIT"
                    )
                    or allow_general_framework_claims
                )
            ),
        }
    # CGFP L. 822-1 to L. 822-5 establish the ordinary sick-leave framework
    # for civil servants across the three public-service branches. The bundled
    # snapshot is contextual only; claims require a dated official article.
    if (
        title_folded.startswith("code general de la fonction publique")
        and article_ref in {f"l822 {number}" for number in range(1, 6)}
    ):
        return {
            "scope": "COMMON_PUBLIC_SERVICE",
            "evidence": [
                f"Article {article_ref.upper()} du CGFP : congé de maladie ordinaire",
                "Le texte statutaire commun doit être complété par les règles d'application du versant concerné",
            ],
            "analysis_eligible": True,
            "claim_eligible": verified_cgfp_article,
        }

    # The statutory waiting-day rule is Article 115 of the 2017 Finance Act.
    corpus = _fold((title + " " + text)[:500_000])
    if (
        "loi n 2017 1837" in title_folded
        and ("article 115" in corpus or article_ref == "115")
        and ("agents publics" in corpus or "agent public" in corpus)
    ):
        return {
            "scope": "COMMON_PUBLIC_SERVICE",
            "evidence": ["Article 115 de la loi n° 2017-1837 : délai de carence des agents publics"],
            "analysis_eligible": True,
            "claim_eligible": source.get("source_type") == "LEGIFRANCE_LODA",
        }

    # Articles L. 822-18 to L. 822-23 govern service-related accidents,
    # commuting accidents and occupational disease. They are applicable to
    # territorial civil servants; the FPT implementing framework is notably
    # set out in decree n° 87-602. Keep snapshots contextual, not claim evidence.
    if (
        target_versant == "FPT"
        and title_folded.startswith("code general de la fonction publique")
        and article_ref in {f"l822 {number}" for number in range(18, 24)}
    ):
        return {
            "scope": (
                "FPT" if verified_cgfp_article or source.get("source_type") == "CGFP_SNAPSHOT"
                else "GENERAL_PUBLIC_SERVICE"
            ),
            "evidence": [
                f"Article {article_ref.upper()} du CGFP : disposition relative aux accidents de service, accidents de trajet ou maladies contractées en service des fonctionnaires",
                "Pour la FPT, compléter par le décret n° 87-602 du 30 juillet 1987 ; ne pas transposer ce régime aux agents contractuels",
            ],
            "analysis_eligible": True,
            "claim_eligible": verified_cgfp_article and functionary_status_confirmed,
        }
    # Articles L. 332-8 to L. 332-14 belong to the CGFP subsection devoted
    # specifically to permanent contractual employment in the FPT. Their
    # individual wording does not always repeat the territorial scope.
    if (
        title_folded.startswith("code general de la fonction publique")
        and article_ref in {f"l332 {number}" for number in range(8, 15)}
    ):
        return {
            "scope": "FPT",
            "evidence": [
                f"Article {article_ref.upper()} situé dans la sous-section FPT des emplois permanents contractuels",
                "Régime des recrutements contractuels : vérifier le fondement du contrat et les conditions propres à l'article avant toute conclusion individuelle",
            ],
            "analysis_eligible": target_versant == "FPT",
            "claim_eligible": target_versant == "FPT" and verified_cgfp_article,
        }
    # Dikévia handles French public-service law in the selected versant.
    # Exclude EU instruments by structured metadata before looking at generic
    # public-service wording that may also appear in comparative documents.
    european_metadata = _fold(" ".join(str(source.get(key) or "") for key in (
        "jurisdiction", "source_type", "official_source", "document_kind"
    )))
    direct_eu_instrument_title = title_folded.startswith((
        "directive ue ", "directive europeenne ", "reglement ue ",
        "reglement europeen ", "decision ue ", "decision europeenne ",
    ))
    if direct_eu_instrument_title or any(marker in european_metadata for marker in (
        "european union", "union europeenne", "eur lex", "eurlex",
        "eu regulation", "eu directive", "european directive",
        "european treaty", "european law", "droit europeen",
        "convention europeenne",
    )) or _fold(str(source.get("jurisdiction") or "")) in {"eu", "ue"}:
        return {
            "scope": "OUT_OF_SCOPE_EUROPEAN_LAW",
            "evidence": ["Instrument de droit de l'Union européenne hors périmètre Dikévia"],
            "analysis_eligible": False,
        }

    # The decree applies CGFP L. 714-4 to territorial employers. Its references
    # to State bodies establish equivalences and do not determine its versant.
    if (
        source.get("document_kind") == "DECREE"
        and _fold(str(source.get("official_number") or "")) == "91 875"
        and re.match(r"^decret (?:n )?91 875(?: |$)", title_folded)
    ):
        return {
            "scope": "FPT",
            "evidence": [
                "Décret n° 91-875 : cadre territorial du régime indemnitaire et équivalences avec les corps de l'État",
                "La délibération locale et les conditions propres à l'indemnité restent à vérifier",
            ],
            "analysis_eligible": target_versant == "FPT",
            "claim_eligible": (
                target_versant == "FPT"
                and (stored_normative_version or (
                    source.get("source_type") == "LEGIFRANCE_LODA"
                    and source.get("source_status") == "OFFICIAL_TEXT_ID_VERIFIED"
                ))
            ),
        }

    if (
        target_versant == "FPT"
        and (stored_normative_version or (
            source.get("source_type") == "LEGIFRANCE_LODA"
            and source.get("source_status") == "OFFICIAL_TEXT_ID_VERIFIED"
        ))
        and source.get("document_kind") == "LAW"
        and _fold(str(source.get("official_number") or "")) == "68 1250"
        and re.match(r"^loi (?:n )?68 1250\b", title_folded)
        and (
            "sont prescrites au profit de l etat des departements et des communes"
            in _fold(str(source.get("full_text") or text)[:12000])
            or (
                # The exact official article 2 governs interruption of the
                # same prescription whose territorial ambit is set by article 1.
                stored_normative_version
                and source.get("source_version_id") == "LEGIARTI000006528554"
                and article_ref == "2"
                and _fold(str(source.get("full_text") or text)).startswith("la prescription est interrompue")
            )
        )
    ):
        return {
            "scope": "FPT",
            "evidence": ["La loi n° 68-1250 vise expressément les départements et les communes."],
            "analysis_eligible": True,
            "claim_eligible": True,
        }

    fpt_hits = [marker for marker in _FPT_MARKERS if _fold(marker) in corpus]
    fph_hits = [marker for marker in _FPH_MARKERS if _fold(marker) in corpus]
    fpe_hits = [marker for marker in _FPE_MARKERS if _fold(marker) in corpus]
    fph_context_hits = [marker for marker in _FPH_CONTEXT_MARKERS if _fold(marker) in corpus]
    fpe_context_hits = [marker for marker in _FPE_CONTEXT_MARKERS if _fold(marker) in corpus]

    # A territorial reference buried in the body must not override a source
    # whose title identifies it as an FPE/FPH instrument. Titles are a stronger
    # signal of the document's primary scope than incidental cross-references.
    title_fpt_hits = [marker for marker in _FPT_MARKERS if _fold(marker) in title_folded]
    title_fpe_hits = [marker for marker in _FPE_MARKERS if _fold(marker) in title_folded]
    title_fph_hits = [marker for marker in _FPH_MARKERS if _fold(marker) in title_folded]
    common_scope_hits = [
        marker for marker in _COMMON_PUBLIC_SERVICE_MARKERS
        if _fold(marker) in corpus
    ]
    # An explicit statement that a provision covers all three branches takes
    # precedence over a title that names only two of them.
    if common_scope_hits:
        return {
            "scope": "COMMON_PUBLIC_SERVICE",
            "evidence": common_scope_hits[:3],
            "analysis_eligible": True,
            "claim_eligible": True,
        }

    # Narrow FPT reference bridge: decree n° 2014-513 defines the State
    # RIFSEEP framework (including IFSE/CIA), which is a reference for the
    # territorial equivalence mechanism. It is not directly applicable to
    # territorial agents; the decree n° 91-875 and the local deliberation
    # remain necessary to establish the FPT framework.
    rifseep_reference_text = _fold(" ".join((title, text)))
    is_rifseep_reference = (
        target_versant == "FPT"
        and verified_legal_text
        and "2014 513" in title_folded
        and any(marker in rifseep_reference_text for marker in (
            "regime indemnitaire tenant compte des fonctions",
            "indemnite de fonctions de sujetions et d expertise",
            "indemnite de fonctions de sujეტions et d expertise",
            "rifseep",
        ))
    )
    if is_rifseep_reference:
        return {
            "scope": "FPT_REFERENCE",
            "evidence": [
                "Décret n° 2014-513 : cadre RIFSEEP de l'État utilisé comme référence ; "
                "ne prouve pas une application directe aux agents territoriaux"
            ],
            "analysis_eligible": True,
            "claim_eligible": True,
        }

    if title_fpe_hits and title_fph_hits and not title_fpt_hits:
        return {
            "scope": "MIXED_OR_CONFLICTING_PUBLIC_SERVICE_SCOPE",
            "evidence": title_fpe_hits[:2] + title_fph_hits[:2],
            "analysis_eligible": False,
            "claim_eligible": False,
        }
    if (title_fpe_hits or title_fph_hits) and not title_fpt_hits:
        title_scope = "FPH" if title_fph_hits else "FPE"
        return {
            "scope": title_scope,
            "evidence": (title_fph_hits or title_fpe_hits)[:3],
            "analysis_eligible": title_scope == target_versant,
            "claim_eligible": title_scope == target_versant,
        }

    # Narrow FPT bridge: decree n° 2002-60 is the IHTS reference regime
    # used through the territorial indemnity framework. The prompt still
    # requires decree n° 91-875 and the local deliberation to be checked.
    is_ihts_reference = (
        "2002 60" in title_folded
        and "indemnites horaires pour travaux supplementaires" in title_folded
    )
    if is_ihts_reference:
        return {
            "scope": "FPT_REFERENCE",
            "evidence": ["Décret 2002-60 : référence IHTS à vérifier avec le décret 91-875 et la délibération locale"],
            "analysis_eligible": target_versant == "FPT",
            "claim_eligible": target_versant == "FPT",
        }

    # A common rule may support analysis for the selected versant only when
    # the source itself explicitly identifies all three branches. Generic
    # public-service wording is not sufficient evidence of cross-branch scope.
    # When the title does not establish a primary branch, simultaneous State
    # and hospital references in the relevant passage are ambiguous. Do not
    # let the later single-branch fallback silently prefer FPH.
    if (
        fpe_hits and (fph_hits or fph_context_hits)
        or fph_hits and (fpe_hits or fpe_context_hits)
    ) and not (title_fpt_hits or title_fpe_hits or title_fph_hits) and not common_scope_hits:
        return {
            "scope": "MIXED_OR_CONFLICTING_PUBLIC_SERVICE_SCOPE",
            "evidence": fpe_hits[:2] + fph_hits[:2] + fpe_context_hits[:1] + fph_context_hits[:1],
            "analysis_eligible": False,
            "claim_eligible": False,
        }
    # A source containing competing territorial and State/hospital markers
    # is not safe FPT proof, even when one marker appears in its title.
    if title_fpt_hits and (title_fpe_hits or title_fph_hits):
        return {
            "scope": "MIXED_OR_CONFLICTING_PUBLIC_SERVICE_SCOPE",
            "evidence": title_fpt_hits[:2] + title_fpe_hits[:1] + title_fph_hits[:1],
            "analysis_eligible": False,
            "claim_eligible": False,
        }

    # If the body contains competing versant markers and the title does not
    # identify a territorial instrument, its primary scope is unresolved.
    if fpt_hits and (fpe_hits or fph_hits or fpe_context_hits or fph_context_hits) and not title_fpt_hits:
        return {
            "scope": "OUT_OF_SCOPE_OR_UNCONFIRMED",
            "evidence": (fpt_hits[:2] + fpe_hits[:1] + fph_hits[:1] + fpe_context_hits[:1] + fph_context_hits[:1]),
            "analysis_eligible": False,
        }

    if fpt_hits:
        return {
            "scope": "FPT",
            "evidence": fpt_hits[:3],
            "analysis_eligible": target_versant == "FPT",
            "claim_eligible": target_versant == "FPT",
        }
    if fph_hits:
        return {
            "scope": "FPH",
            "evidence": fph_hits[:3],
            "analysis_eligible": target_versant == "FPH",
            "claim_eligible": target_versant == "FPH",
        }
    if fpe_hits:
        return {
            "scope": "FPE",
            "evidence": fpe_hits[:3],
            "analysis_eligible": target_versant == "FPE",
            "claim_eligible": target_versant == "FPE",
        }

    # Administrative case law often names the local employer ("commune de…")
    # rather than repeating the words "fonction publique territoriale".
    # Accept that combination only when the same decision also concerns an
    # employment/HR subject; a municipal planning case must not pass this guard.
    local_employer_hits = [
        marker for marker in _LOCAL_EMPLOYER_MARKERS if _fold(marker) in corpus
    ]
    employment_context_hits = [
        marker for marker in _EMPLOYMENT_CONTEXT_MARKERS if _fold(marker) in corpus
    ]
    if target_versant == "FPT" and local_employer_hits and employment_context_hits:
        return {
            "scope": "FPT",
            "evidence": (local_employer_hits[:2] + employment_context_hits[:2]),
            "analysis_eligible": True,
        }

    general_hits = [marker for marker in _GENERAL_MARKERS if _fold(marker) in corpus]
    if len(general_hits) >= 2:
        return {
            "scope": "GENERAL_PUBLIC_SERVICE",
            "evidence": general_hits[:3],
            # May be supplied to the model as context, but never as proof
            # of FPT applicability or as direct support for a legal claim.
            "analysis_eligible": True,
            "claim_eligible": False,
        }
    if general_hits:
        return {
            "scope": "GENERAL_PUBLIC_SERVICE",
            "evidence": general_hits[:2],
            "analysis_eligible": False,
            "claim_eligible": False,
        }
    return {
        # Do not let an unclassified document enter the AI evidence set.
        # The user-facing research may still disclose it as an unverified lead.
        "scope": "OUT_OF_SCOPE_OR_UNCONFIRMED",
        "evidence": general_hits[:2],
        "analysis_eligible": False,
    }

_IHTS_QUERY_MARKERS = (
    "heures supplementaires", "heure supplementaire", "heures sup",
    "heures supp", "heures supolementaires", "heure supolementaire",
    "ihts", "travaux supplementaires",
)

_IHTS_SOURCE_MARKERS = (
    "indemnites horaires pour travaux supplementaires",
    "indemnite horaire pour travaux supplementaires",
    "indemnites horaires de travaux supplementaires",
    "ihts",
    "2002 60",
    "91 875",
    "repos compensateur des heures supplementaires",
    "repos compensateur au titre des heures supplementaires",
)


def is_ihts_question(question: str) -> bool:
    """Identify overtime/IHTS questions that need the territorial implementing decree."""
    folded_question = _fold(str(question or ""))
    return any(_fold(marker) in folded_question for marker in _IHTS_QUERY_MARKERS)


def is_complementary_working_time_authority(question: str, source: dict[str, Any]) -> bool:
    """Keep distinct legal layers when the query explicitly calls for them."""
    if source.get("source_type") != "LEGIFRANCE_LODA" and not is_verified_stored_normative_version(source):
        return False
    number = _fold(str(source.get("official_number") or ""))
    query = _fold(question)
    if number == "2020 592":
        return bool(re.search(r"\b(?:temps non complet|heures complementaires)\b", query))
    if number == "68 1250":
        return bool(re.search(r"\b(?:prescription|creance|creances)\b", query))
    if number in {"2001 623", "2000 815"}:
        return bool(re.search(r"\b(?:cycles?|annualisation|compteur)\b", query))
    return False


def is_ihts_relevant_source(
    question: str, source: dict[str, Any], target_versant: str = "FPT",
) -> bool:
    """Apply the IHTS-specific FPT guard only to territorial public-service questions."""
    if str(target_versant or "FPT").upper() != "FPT" or not is_ihts_question(question):
        return True

    title = str(source.get("title") or "")
    article = str(source.get("article") or source.get("article_id") or "")
    text = str(source.get("full_text") or source.get("text") or source.get("excerpt") or "")
    corpus = _fold((title + " " + article + " " + text)[:500_000])

    # Explicitly exclude unrelated CGFP provisions that use "heures
    # supplémentaires" to describe CPF credits or union time credits.
    excluded_articles = ("r422 96", "l422 15", "r214 28", "r214 32", "r214 33")
    if any(_fold(code) in corpus for code in excluded_articles):
        return False

    # Generic mentions of extra hours are not enough: require the IHTS
    # terminology or one of the implementing/reference decrees.
    return any(_fold(marker) in corpus for marker in _IHTS_SOURCE_MARKERS)



# Narrow topic families used only to reject an obviously unrelated retrieval hit.
# They are not legal taxonomies: broad or unclassified sources remain eligible
# for review so that cross-cutting provisions are not accidentally discarded.
_TOPIC_FAMILIES = {
    DISABILITY_WORKPLACE_TOPIC["scope_key"]: DISABILITY_WORKPLACE_TOPIC["scope_markers"],
    "SICK_LEAVE": (
        "conge maladie", "conge de maladie", "conge longue maladie",
        "conge longue duree", "maladie professionnelle", "arret maladie",
    ),
    # Ordinary sick leave (CMO) and service-related leave (CITIS) are
    # legally distinct mechanisms. Do not let shared "congé de maladie"
    # wording make a CITIS provision evidence for an ordinary sick-leave query.
    "ORDINARY_SICK_LEAVE": (
        "conge de maladie ordinaire", "maladie ordinaire", "cmo",
        "jour de carence", "jours de carence",
    ),
    "CITIS": (
        "citis", "conge pour invalidite temporaire imputable au service",
        "invalidite temporaire imputable au service", "accident de service",
        "accident de trajet", "maladie contractee en service",
    ),
    "LEAVE": (
        "conges annuels", "conge annuel", "conges bonifies",
        "autorisation speciale d absence", "absence pour raison familiale",
        "compte epargne temps",
    ),
    "NBI": (
        "nouvelle bonification indiciaire", "nbi",
    ),
    "REMUNERATION": (
        "remuneration", "traitement indiciaire", "regime indemnitaire",
        "rifseep", "ifse", "nbi", "indemnite", "prime", "paie",
    ),
    "WORKING_TIME": (
        "temps de travail", "duree du travail", "heures supplementaires",
        "travaux supplementaires", "ihts", "astreinte", "annualisation",
        "repos compensateur", "cycle de travail", "cycles de travail",
        "horaires de travail", "horaire de travail", "horaires collectifs", "horaires individuels",
    ),
    "PART_TIME": (
        "temps partiel", "decret 2004 777",
    ),
    "THERAPEUTIC_PART_TIME": (
        "temps partiel pour raison therapeutique", "temps partiel therapeutique",
        "mi temps therapeutique", "mi-temps therapeutique", "tpt",
    ),
    "NON_COMPLETE_TIME": (
        "temps non complet", "heures complementaires", "decret 2020 592",
    ),
    "DISCIPLINE": (
        "discipline", "disciplinaire", "procedure disciplinaire",
        "sanction disciplinaire", "conseil de discipline",
        "exclusion temporaire", "blame", "revocation",
    ),
    "TELEWORK": (
        "teletravail", "travail a distance",
    ),
    "FUNCTIONAL_PROTECTION": (
        "protection fonctionnelle", "harcelement moral", "harcelement sexuel",
        "agissement sexiste",
    ),
    "FAMILY_BEREAVEMENT": (
        "deces d un proche", "deces d un membre de la famille",
        "deces d un ascendant", "deces du grand pere", "deces de la grand mere",
        "deces de son grand pere", "deces de sa grand mere",
        "deces de mon grand pere", "deces de ma grand mere",
        "grand pere decede", "grand mere decedee", "grand parent decede",
        "obseques", "autorisation d absence pour deces", "conge pour deces",
        "conge de deuil", "justificatif de deces", "acte de deces",
    ),
    "UNION_ASSISTANCE": (
        "accompagnement syndical", "assistance syndicale",
        "accompagnement par un representant syndical",
        "assistance d un representant syndical",
        "assiste par un representant syndical", "assiste par un defenseur",
        "se faire assister", "assistance par un defenseur",
        "assistance d un defenseur", "assistance du fonctionnaire",
        "droits de la defense", "entretien disciplinaire",
        "entretien prealable", "convocation a un entretien hierarchique",
    ),
    "AGGRESSION_AGENT_PROTECTION": (
        "agression", "agresse par un usager", "agressions",
        "violence", "menace d un usager", "insulte d un usager",
        "incident avec un usager", "signalement d agression",
    ),
    "TERMINATION_OF_TITULAR": (
        # Query-side expressions must classify the question too; keep generic
        # "titulaire" out of this family because it also appears in unrelated
        # CST provisions (e.g. titular members and substitutes).
        "me virer", "peut me virer", "me mettre dehors", "mettre dehors",
        "me licencier", "peut me licencier", "mettre fin a mes fonctions",
        "fin de mes fonctions", "licenciement", "radiation des cadres",
        "perte de la qualite de fonctionnaire", "cessation definitive de fonctions",
        "insuffisance professionnelle", "abandon de poste", "suppression d emploi",
    ),
    "STAFFING_AND_WORK_CONDITIONS": (
        "manque de personnel", "pas assez d agents", "pas suffisamment d agents",
        "on manque d agents", "on est pas assez nombreux", "on n est pas assez nombreux",
        "sous effectif", "effectif reduit", "effectifs insuffisants",
        "mon service est en sous effectif", "surcharge de travail",
        "charge de travail", "conditions de travail", "risques psychosociaux",
        "risques professionnels", "prevention des risques", "evaluation des risques",
        "sante et securite", "hygiene et securite", "conditions d hygiene et de securite",
        "protection de la sante physique et mentale", "medecine preventive",
        "service de medecine preventive", "assistant de prevention",
        "conseiller de prevention", "danger grave et imminent",
        "document unique", "formation specialisee", "comite social territorial",
    ),
    "UNION_RIGHTS": (
        "droit syndical", "autorisation speciale d absence syndicale",
        "decharge d activite de service", "heures de delegation",
        "local syndical", "activite syndicale",
        "suivi des agents a activite syndicale",
    ),
    "CST": (
        "comite social territorial", "formation specialisee",
        "comite technique", "instance de dialogue social",
    ),
    "REPORT_HIERARCHICAL_CONTESTATION": (
        "rapport hierarchique", "rapport contre moi", "rapport fait contre moi",
        "mon chef m a fait un rapport", "mon chef m as fait un rapport", "mon superieur m a fait un rapport", "mon superieur m as fait un rapport", "mon superieur m a redige un rapport", "mon superieur m as redige un rapport", "mon superieur m a transmis un rapport", "mon superieur m as transmis un rapport", "mon chef m a redige un rapport", "mon chef m as redige un rapport", "mon chef m a transmis un rapport", "mon chef m as transmis un rapport", "mon chef a fait un rapport", "mon superieur a fait un rapport",
        "rapport a charge", "rapport defavorable", "rapport circonstancie",
        "rapport precisant les faits reproches",
        "contester un rapport de mon chef", "contester le rapport de mon superieur",
    ),
    "INDIVIDUAL_FILE": (
        "dossier individuel", "communication du dossier", "consultation du dossier",
        "acces au dossier", "pieces du dossier", "documents verses au dossier",
        "verse au dossier individuel",
    ),
    "PROFESSIONAL_EVALUATION": (
        "entretien professionnel", "evaluation professionnelle", "evaluation annuelle",
        "compte rendu d evaluation", "compte rendu d entretien",
        "valeur professionnelle", "appreciation de la valeur professionnelle",
    ),
    "AVAILABILITY": (
        "disponibilite", "mise en disponibilite", "disponibilite pour convenances personnelles",
        "convenances personnelles", "disponibilite d office", "disponibilite sur demande",
    ),
    "CONTRACTUAL_STATUS": (
        "agent contractuel", "agents contractuels", "contractuel territorial",
        "contractuelle", "cdd", "cdi", "contrat a duree determinee",
        "contrat a duree indeterminee",
    ),
    "CONTRACT_CDI_SIX_YEARS": (
        "6 ans", "six ans", "six annees", "l332 8", "l332 9", "l332 10",
        "l332 11", "l332 12", "l332 23", "l452 44",
        "interruption entre deux contrats", "meme categorie hierarchique",
    ),
    # Lexical false positives seen in official search results: these are
    # evaluations of policies, senior ministry jobs or recruitment skills,
    # not annual appraisals of territorial staff.
    "OTHER_EVALUATION": (
        "emplois superieurs", "evaluation des emplois", "politiques rh",
        "evaluation des politiques", "evaluation des competences",
        "competences en matiere de recrutement",
    ),
}


# These markers are static legal vocabulary, not user data. Normalize once
# rather than on every source/axis comparison.
_FOLDED_TOPIC_FAMILY_MARKERS = {
    family: tuple(f" {_fold(marker)} " for marker in markers)
    for family, markers in _TOPIC_FAMILIES.items()
}


def _matched_topic_families(value: str, *, folded: str | None = None) -> set[str]:
    padded_text = f" {_fold(value) if folded is None else folded} "
    matched = {
        family
        for family, markers in _FOLDED_TOPIC_FAMILY_MARKERS.items()
        if any(marker in padded_text for marker in markers)
    }
    # CET is also the ordinary French demonstrative "cet". Recognize it as
    # an acronym only when explicitly written in uppercase; the full phrase
    # "compte épargne-temps" is recognized regardless of capitalization.
    if re.search(r"\bCET\b", value):
        matched.add("LEAVE")
    return matched


def _nbi_cgfp_article(source: dict[str, Any], title_folded: str) -> bool:
    # Topic relevance is not proof of authenticity or temporal applicability.
    # Require the code identity as well as the article number, independent of
    # whether the text came from live PISTE, LEGI or a contextual snapshot.
    if not title_folded.startswith("code general de la fonction publique"):
        return False
    article = _fold(str(
        source.get("article") or source.get("article_id")
        or source.get("article_number") or source.get("official_number") or ""
    ))
    return re.sub(r"[^a-z0-9]", "", article) in {"l71212", "l71213"}


class SourceTopicEvidence:
    """Reuse document classification within a turn across its search axes."""

    def __init__(self, source: dict[str, Any]):
        self.source = source

    @cached_property
    def features(self) -> tuple[set[str], bool, str]:
        source = self.source
        source_text = " ".join(str(source.get(key) or "") for key in (
            "title", "article", "official_number", "excerpt", "text", "full_text"
        ))
        source_text_folded = _fold(source_text[:500_000])
        source_topics = _matched_topic_families(
            source_text[:500_000], folded=source_text_folded,
        )
        report_context_markers = (
            "communication des documents", "communication des pieces",
            "acces aux documents administratifs", "droit d acces aux documents",
            "observations ecrites", "presenter des observations",
            "respect du contradictoire", "procedure contradictoire",
            "droit d etre entendu", "consultation des pieces",
        )
        unclassified_report_context = (
            not source_topics
            and any(_fold(marker) in source_text_folded for marker in report_context_markers)
        )
        source_article_ref = _fold(str(source.get("article") or source.get("article_id") or ""))
        source_article_number_raw = " ".join(
            str(source.get(key) or "") for key in ("article", "article_id", "article_number")
        )
        source_article_number_match = re.search(r"\b(14|15)\b", _fold(source_article_number_raw))
        source_article_number = source_article_number_match.group(1) if source_article_number_match else ""
        source_title_folded = _fold(str(source.get("title") or ""))
        if _nbi_cgfp_article(source, source_title_folded):
            source_topics.add("NBI")
        if source_title_folded.startswith("code general de la fonction publique"):
            code_ref = _fold(str(
                source.get("article") or source.get("article_id")
                or source.get("article_number") or source.get("official_number") or ""
            ))
            if settings.juris_corpus_crosscheck_enabled and re.fullmatch(r"[lr]53[0-3] \d+(?: \d+)*", code_ref):
                # CGFP Book V Title III: topic classification only. The article
                # number is not proof of authenticity, applicability or scope.
                source_topics.add("DISCIPLINE")
            if code_ref in {f"l822 {number}" for number in range(18, 24)}:
                source_topics.add("CITIS")
            if code_ref in {f"l332 {number}" for number in range(8, 15)}:
                source_topics.add("CONTRACTUAL_STATUS")
        if (
            source_title_folded.startswith("code general de la fonction publique")
            and source_article_ref in {f"l822 {number}" for number in range(1, 6)}
        ):
            source_topics.add("ORDINARY_SICK_LEAVE")
        if (
            source_title_folded.startswith("code general de la fonction publique")
            and source_article_ref in {f"l823 {number}" for number in range(1, 7)}
        ):
            source_topics.add("THERAPEUTIC_PART_TIME")
        if "loi n 2017 1837" in source_title_folded and "article 115" in _fold(source_text):
            source_topics.add("ORDINARY_SICK_LEAVE")
        cmo_pay_evidence = (
            source_article_ref in {f"l822 {number}" for number in range(1, 6)}
            or (
                ("decret n 87 602" in source_title_folded or "decret 87 602" in source_title_folded)
                and source_article_number in {"14", "15"}
            )
            or (
                ("loi n 2017 1837" in source_title_folded or "loi 2017 1837" in source_title_folded)
                and source_article_ref in {"115", "article 115"}
            )
        )
        if cmo_pay_evidence:
            source_topics.add("ORDINARY_SICK_LEAVE")
        return source_topics, unclassified_report_context, source_title_folded


def is_topic_relevant_source(
    question: str, source: dict[str, Any], target_versant: str = "FPT",
    *, topic_evidence: SourceTopicEvidence | None = None,
) -> bool:
    """Reject only a source clearly belonging to another recognized topic family.

    Sources with no recognized family are retained as potentially cross-cutting
    legal provisions. This deliberately favors recall over aggressive filtering.
    """
    question_topics = _matched_topic_families(question)
    if not question_topics:
        return True
    source_topics, unclassified_report_context, source_title_folded = (
        topic_evidence or SourceTopicEvidence(source)
    ).features
    unclassified_report_context = (
        "REPORT_HIERARCHICAL_CONTESTATION" in question_topics and unclassified_report_context
    )
    # A therapeutic part-time question is narrower than ordinary part-time
    # work. Generic time-work guides and ordinary part-time provisions are not
    # evidence for the therapeutic scheme unless the source itself addresses TPT.
    if (
        "THERAPEUTIC_PART_TIME" in question_topics
        and "THERAPEUTIC_PART_TIME" not in source_topics
    ):
        return False

    # Do not let the similar wording "extra hours" merge two distinct FPT
    # regimes: decree 2004-777 concerns part-time IHTS conditions, while
    # decree 2020-592 governs complementary hours for permanent non-complete
    # jobs. A source explicitly limited to the opposite status is not evidence
    # for the user's status unless it also addresses that status.
    if str(target_versant or "FPT").upper() == "FPT" and (
        "PART_TIME" in question_topics
        and "NON_COMPLETE_TIME" in source_topics
        and "PART_TIME" not in source_topics
    ):
        return False
    if str(target_versant or "FPT").upper() == "FPT" and (
        "NON_COMPLETE_TIME" in question_topics
        and "PART_TIME" in source_topics
        and "NON_COMPLETE_TIME" not in source_topics
    ):
        return False
    # The six-year CDI route is a specific legal mechanism. Apply this
    # guard before the generic CONTRACTUAL_STATUS intersection below: a
    # provision about contract agents (e.g. end-of-contract compensation or
    # retirement) is not evidence of the six-year conversion mechanism.
    if "CONTRACT_CDI_SIX_YEARS" in question_topics and (
        "CONTRACT_CDI_SIX_YEARS" not in source_topics
    ):
        return False

    # Ordinary sick-leave questions need an ordinary-sick-leave source:
    # generic long-term leave or unrelated health provisions are not enough.
    if (
        "ORDINARY_SICK_LEAVE" in question_topics
        and "ORDINARY_SICK_LEAVE" not in source_topics
    ):
        return False

    # A CITIS source cannot support an ordinary sick-leave question merely
    # because both mechanisms concern an interruption of work for health reasons.
    if (
        "CITIS" in source_topics
        and "CITIS" not in question_topics
        and ("SICK_LEAVE" in question_topics or "ORDINARY_SICK_LEAVE" in question_topics)
    ):
        return False

    # A specific bereavement question must not be satisfied by unrelated leave rules.
    if "FAMILY_BEREAVEMENT" in question_topics and "FAMILY_BEREAVEMENT" not in source_topics:
        return False
    # Generic union-rights administration is not proof of a right to assistance
    # at a particular meeting; disciplinary defence remains a related lead.
    if "UNION_ASSISTANCE" in question_topics and not (
        {"UNION_ASSISTANCE", "DISCIPLINE"} & source_topics
    ):
        return False
    # Aggression by a service user requires protection, health/safety or work-condition material.
    if "AGGRESSION_AGENT_PROTECTION" in question_topics and not (
        {"FUNCTIONAL_PROTECTION", "SICK_LEAVE", "STAFFING_AND_WORK_CONDITIONS"} & source_topics
    ):
        # An allegation of aggression in a disciplinary case is not the same
        # legal mechanism as protection of an agent assaulted by a service user.
        # Preserve the independently explicit disciplinary topic; all other
        # relevance, source scope, temporal and proof gates still apply.
        if not (settings.juris_corpus_crosscheck_enabled
                and "DISCIPLINE" in question_topics and "DISCIPLINE" in source_topics):
            return False
    if "REPORT_HIERARCHICAL_CONTESTATION" in question_topics and not unclassified_report_context and not (
        {"REPORT_HIERARCHICAL_CONTESTATION", "INDIVIDUAL_FILE", "DISCIPLINE", "PROFESSIONAL_EVALUATION"}
        & source_topics
    ):
        return False

    # A specific disability/accommodation question must be supported by a passage
    # that addresses disability, appropriate measures or workplace adaptation.
    other_question_topics = question_topics - {DISABILITY_WORKPLACE_TOPIC["scope_key"]}
    if (
        DISABILITY_WORKPLACE_TOPIC["scope_key"] in question_topics
        and DISABILITY_WORKPLACE_TOPIC["scope_key"] not in source_topics
        and not (other_question_topics & source_topics)
    ):
        return False

    # NBI is a distinct statutory mechanism. A stray mention of the acronym in
    # a broad CGFP provision or unrelated administrative instrument is not enough:
    # retain only NBI-titled instruments and the two directly targeted CGFP articles.
    if "NBI" in question_topics:
        nbi_specific_title = (
            "nouvelle bonification indiciaire" in source_title_folded
            or re.search(r"\bnbi\b", source_title_folded) is not None
        )
        nbi_cgfp_article = _nbi_cgfp_article(source, source_title_folded)
        nbi_specific_decree = any(
            marker in source_title_folded
            for marker in ("decret n 93 863", "decret 93 863", "decret n 2006 779",
                           "decret 2006 779", "decret n 2006 780", "decret 2006 780")
        )
        if not (nbi_specific_title or nbi_cgfp_article or nbi_specific_decree):
            return False
        # Exclude NBI instruments explicitly limited to national police/gendarmerie from FPT answers.
        if any(marker in source_title_folded for marker in ("gendarmerie nationale", "police nationale")):
            return False

    if question_topics & source_topics:
        return True

    # Strict question families reject generic keyword hits that cannot be
    # tied to the requested legal mechanism. Annual-appraisal questions retain
    # unclassified cross-cutting procedural sources as a narrow exception.

    strict_topics = {
        "TERMINATION_OF_TITULAR",
        "NBI",
        "STAFFING_AND_WORK_CONDITIONS",
        # Evaluation searches are especially prone to lexical false positives:
        # generic references to evaluating risks, health, senior civil-service
        # jobs or skills are not evidence about the annual FPT appraisal report.
        "PROFESSIONAL_EVALUATION",
        "CONTRACT_CDI_SIX_YEARS",
        "AVAILABILITY",
        "CONTRACTUAL_STATUS",
        "REPORT_HIERARCHICAL_CONTESTATION",
        "FAMILY_BEREAVEMENT",
        "UNION_ASSISTANCE",
        "AGGRESSION_AGENT_PROTECTION",
    }
    if str(target_versant or "FPT").upper() == "FPT" and question_topics & strict_topics:
        related_strict_source = (
            (
                "AGGRESSION_AGENT_PROTECTION" in question_topics
                and bool({
                    "FUNCTIONAL_PROTECTION", "SICK_LEAVE",
                    "STAFFING_AND_WORK_CONDITIONS",
                } & source_topics)
            )
            or (
                "REPORT_HIERARCHICAL_CONTESTATION" in question_topics
                and bool({
                    "INDIVIDUAL_FILE", "DISCIPLINE", "PROFESSIONAL_EVALUATION",
                } & source_topics)
            )
            or (
                "UNION_ASSISTANCE" in question_topics
                and "DISCIPLINE" in source_topics
            )
        )
        # Annual-appraisal questions retain a narrow unclassified procedural
        # exception. The other strict families need an explicit related source.
        if not related_strict_source and not unclassified_report_context and (
            "PROFESSIONAL_EVALUATION" not in question_topics or source_topics
        ):
            return False
    if not source_topics:
        return True

    # Some legal mechanisms are structurally connected even when a text is
    # indexed under a neighboring family (e.g. IHTS within the territorial
    # compensation/indemnity framework). Keep these narrowly defined bridges.
    related_families = {
        "WORKING_TIME": {"REMUNERATION"},
        "REMUNERATION": {"WORKING_TIME", "SICK_LEAVE"},
        "SICK_LEAVE": {"REMUNERATION"},
        "AGGRESSION_AGENT_PROTECTION": {
            "FUNCTIONAL_PROTECTION", "SICK_LEAVE", "STAFFING_AND_WORK_CONDITIONS",
        },
        "UNION_ASSISTANCE": {"DISCIPLINE"},
        "REPORT_HIERARCHICAL_CONTESTATION": {
            "INDIVIDUAL_FILE", "DISCIPLINE", "PROFESSIONAL_EVALUATION",
        },
    }
    return any(
        source_family in related_families.get(question_family, set())
        for question_family in question_topics
        for source_family in source_topics
    )
