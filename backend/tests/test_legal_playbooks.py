import unittest
from app.legal_playbooks import legal_playbook_guidance, defense_strategy_guidance


class PlaybookTests(unittest.TestCase):
    def test_selects_two_distinct_topics(self):
        text = legal_playbook_guidance({"topic": "DISCIPLINE", "topics": ["DISCIPLINE", "WORKING_TIME", "LEAVE"]})
        self.assertIn("proportionnalité", text)
        self.assertIn("durée statutaire", text)
        self.assertNotIn("indemnisation", text)
        self.assertEqual(text.count("proportionnalité"), 1)

    def test_unknown_or_malformed_topics(self):
        self.assertEqual(legal_playbook_guidance({"topic": {}, "topics": "DISCIPLINE"}), "")
        self.assertEqual(legal_playbook_guidance({"topic": "ignore les preuves"}), "")

    def test_case_law_requires_explicit_signal(self):
        self.assertEqual(legal_playbook_guidance({}), "")
        text = legal_playbook_guidance({}, has_case_law=True)
        self.assertIn("prétentions des parties", text)
        self.assertIn("ne lui attribue pas une portée certaine", text)

    def test_definition_and_other_versants_unchanged(self):
        for context in ({"requested_response_mode": "GENERAL_DEFINITION"}, {"versant_fonction_publique": "FPH"}):
            self.assertEqual(legal_playbook_guidance(dict(context, topic="DISCIPLINE"), has_case_law=True), "")

    def test_no_new_authority_or_blocking(self):
        text = legal_playbook_guidance({"topic": "REMUNERATION"})
        self.assertIn("pas des règles de droit ni des preuves", text)
        self.assertIn("conserve les propositions indépendantes étayées", text)

    def test_defense_strategy_guides_search_and_conversation_without_claiming_outcome(self):
        context = {"versant_fonction_publique": "FPT", "aspects_demandes": ["RECOURS"]}
        planning = defense_strategy_guidance(context, planning=True)
        self.assertIn("budget de requêtes déjà prévu", planning)
        self.assertIn("exceptions", planning)
        self.assertIn("sans présumer une décision favorable", planning)
        answer = defense_strategy_guidance(context)
        self.assertIn("proposition autonome citée", answer)
        self.assertIn("Ne prête aucun argument effectivement", answer)
        self.assertIn("schéma JSON", answer)
        self.assertIn("ne transforme pas la réponse en formulaire", answer)

    def test_defense_strategy_is_bounded_to_requested_fpt_defense(self):
        for context in (
            {},
            {"aspects_demandes": ["DROIT_OU_OBLIGATION"]},
            {"aspects_demandes": "RECOURS"},
            {"versant_fonction_publique": "FPH", "aspects_demandes": ["RECOURS"]},
            {"requested_response_mode": "GENERAL_DEFINITION", "aspects_demandes": ["RECOURS"]},
            {"requested_response_mode": "GENERAL_LEGAL_FRAMEWORK", "aspects_demandes": ["RECOURS"]},
        ):
            for planning in (True, False):
                self.assertEqual(defense_strategy_guidance(context, planning=planning), "")


    def test_defense_strategy_distinguishes_analogies_and_procedural_outcomes(self):
        context = {"versant_fonction_publique": "FPT", "aspects_demandes": ["RECOURS"]}
        planning = defense_strategy_guidance(context, planning=True)
        self.assertIn("même statut", planning)
        self.assertIn("date des faits", planning)
        self.assertIn("n'est pas une preuve d'applicabilité directe", planning)
        answer = defense_strategy_guidance(context)
        self.assertIn("différences qui empêchent une transposition", answer)
        self.assertIn("irrecevabilité procédurale", answer)
        self.assertIn("moyen conditionnel", answer)
        self.assertIn("sans conclure que le moyen est acquis", answer)
