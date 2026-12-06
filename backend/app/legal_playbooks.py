"""Bounded FPT analysis instructions; never a source of legal rules."""

_PLAYBOOKS = {
    "DISCIPLINE": "Distingue mesure conservatoire, sanction, compétence, griefs, garanties de défense et proportionnalité ; vérifie les voies de contestation étayées.",
    "REPORT_HIERARCHICAL_CONTESTATION": "Distingue rapport préparatoire et décision faisant grief ; sépare faits allégués, pièces, observations de l'agent et conséquences établies.",
    "TERMINATION_OF_TITULAR": "Identifie la nature exacte de la cessation de fonctions ; distingue motifs, procédure et conséquences, sans assimiler les régimes.",
    "CONTRACTUAL_EMPLOYMENT": "Distingue échéance, non-renouvellement et rupture anticipée ; vérifie statut, nature du contrat, motif et garanties propres au régime documenté.",
    "WORKING_TIME": "Distingue durée statutaire du poste, temps partiel, heures effectives, astreinte et compensation ; vérifie les règles locales nécessaires.",
    "REMUNERATION": "Distingue traitement, bonification indiciaire et indemnités ; vérifie fonctions exercées, statut, conditions et paramètres de calcul documentés.",
    "SICK_LEAVE_AND_SERVICE_INJURY": "Distingue maladie ordinaire et imputabilité au service ; sépare qualification, procédure, dates, pièces et effets sur la rémunération.",
    "LEAVE": "Distingue ouverture du droit, autorisation, report, indemnisation et règles de calendrier ; vérifie le motif et la période pertinents.",
    "UNION_RIGHTS": "Identifie mandat, instance et dispositif d'absence ou de crédit de temps ; distingue compétence, conditions et justificatifs.",
    "STAFFING_AND_WORK_CONDITIONS": "Distingue risque, prévention, organisation du service et compétence des instances ; sépare signalement et décision.",
    "WORKPLACE_INCIDENT_AND_AGENT_PROTECTION": "Distingue événement, lien avec les fonctions, mesures de protection et prise en charge ; ne présume pas les faits non établis.",
    "HARASSMENT_AND_PROTECTION": "Distingue faits allégués, qualification, protection et procédure ; ne présume ni le harcèlement ni son absence.",
    "TELEWORK": "Distingue demande, autorisation, refus et aménagement ; vérifie le cadre national et les actes locaux pertinents.",
}

_CASE_LAW = ("Pour une décision de justice, distingue prétentions des parties, faits, "
             "motifs propres du juge, décision de la juridiction précédente et dispositif. "
             "Un argument cité ou une demande ne démontre pas la solution du juge. "
             "Si l'extrait ne permet pas cette distinction, ne lui attribue pas une portée certaine.")


def legal_playbook_guidance(context: dict, *, has_case_law: bool = False) -> str:
    """Select at most two known topics; never interpolate untrusted strings."""
    if context.get("versant_fonction_publique", "FPT") != "FPT":
        return ""
    if context.get("requested_response_mode") == "GENERAL_DEFINITION":
        return ""
    topics = context.get("topics")
    candidates = [context.get("topic")] + (topics[:12] if isinstance(topics, list) else [])
    selected = []
    for topic in candidates:
        if isinstance(topic, str) and topic in _PLAYBOOKS and topic not in selected:
            selected.append(topic)
        if len(selected) == 2:
            break
    parts = [_PLAYBOOKS[topic] for topic in selected]
    if has_case_law:
        parts.append(_CASE_LAW)
    if not parts:
        return ""
    return ("\nGRILLE D'ANALYSE FACULTATIVE : " + " ".join(parts) +
            " Ces axes sont des questions à vérifier, pas des règles de droit ni des preuves. "
            "N'ajoute aucun fait, droit, délai ou citation sans extrait admissible ; conserve les propositions indépendantes étayées.")
