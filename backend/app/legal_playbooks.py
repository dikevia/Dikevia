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


def defense_strategy_guidance(context: dict, *, planning: bool = False) -> str:
    """Optional defense workflow, not a source of legal rules.

    Reuse the current-turn qualification and existing call budget. Do not
    turn a general explanation into litigation or infer an adverse decision.
    """
    if context.get("versant_fonction_publique", "FPT") != "FPT":
        return ""
    if context.get("requested_response_mode") in {"GENERAL_DEFINITION", "GENERAL_LEGAL_FRAMEWORK"}:
        return ""
    facets = context.get("aspects_demandes")
    if not isinstance(facets, list) or "RECOURS" not in facets:
        return ""
    if planning:
        return (
            "\nRECHERCHE CONTRADICTOIRE DE DEFENSE : dans le budget de requêtes déjà prévu, "
            "cherche les fondements de la contestation, mais aussi les conditions, exceptions "
            "et pouvoirs susceptibles de justifier la décision contestée. Cible les motifs "
            "juridictionnels utiles dans les deux sens, sans présumer une décision favorable "
            "ou défavorable. Distingue la règle de fond, la procédure et les éléments factuels "
            "à établir. Recherche si possible les motifs portant sur le même statut, le même "
            "acte contesté et le même régime juridique à la date des faits ; une analogie "
            "n'est pas une preuve d'applicabilité directe. N'invente ni référence ni grief ; une absence de résultat n'établit pas "
            "l'absence d'argument adverse. Lors d'un affinage, privilégie la lacune déterminante."
        )
    return (
        "\nACCOMPAGNEMENT DE DEFENSE : réponds à la personne comme un interlocuteur juridique, "
        "en partant de son objectif et des faits qu'elle a réellement déclarés. Explique "
        "quel moyen documenté elle peut examiner, pourquoi il importe et ce qu'il reste à établir. "
        "Si les sources admissibles établissent une exception ou un pouvoir de l'administration "
        "pertinent, expose cette limite comme une proposition autonome citée et explique la "
        "réponse possible seulement si elle est étayée. Ne prête aucun argument effectivement "
        "formulé à l'administration en l'absence de pièce. Ne fabrique ni contre-argument, "
        "ni jurisprudence favorable, ni certitude de succès. Distingue moyens de droit, "
        "faits allégués et vérifications pratiques. Pour chaque décision citée à l'appui "
        "ou en limite d'un moyen, compare le statut, l'acte contesté, les faits déterminants "
        "et le droit applicable à la date des faits, dans la mesure établie par les sources. "
        "Signale une analogie comme telle et les différences qui empêchent une transposition. "
        "Ne présente pas une irrecevabilité procédurale comme un rejet du moyen au fond. "
        "Si les conditions ne sont pas établies, formule un moyen conditionnel ou indique "
        "ce qui reste à vérifier, sans conclure que le moyen est acquis. "
        "Par exception à l’interdiction d’ajouter des clés, pour ce parcours de défense seulement, tu peux ajouter à chaque claim le champ facultatif "
        "defense_role : MOYEN, OBJECTION_POSSIBLE ou REPONSE_POSSIBLE. "
        "Cette qualification organise le travail syndical, ne préjuge ni du bien-fondé du moyen "
        "ni de la position réelle de l’administration. Une réponse à une objection doit être "
        "étayée par sa propre citation ; utilise depends_on seulement si les prémisses sont nécessaires. "
        "Si le rôle est incertain, omets le champ. "
        "Préserve les propositions indépendantes "
        "et les conditions factuelles explicites. Respecte le schéma JSON et toutes les "
        "exigences de citations existantes ; ne transforme pas la réponse en formulaire."
    )
