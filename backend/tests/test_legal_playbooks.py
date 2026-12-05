import unittest
from app.legal_playbooks import legal_playbook_guidance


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
