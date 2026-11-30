from datetime import date

from app.orchestrator import _analysis_mode, _case_law_reference_date
from app.schemas import AskRequest


def test_personal_case_without_dates_uses_current_law_mode():
    request = AskRequest(
        employer="NATIONAL",
        question="Mon chef a rédigé un rapport contre moi. A-t-il le droit ?",
    )

    assert request.facts_date is None
    assert request.facts_start_date is None
    assert request.facts_end_date is None
    assert request.situation_ongoing is False
    assert _analysis_mode("PERSONAL_CASE", False) == "PERSONAL_CASE_WITHOUT_FACTS_DATE"


def test_ongoing_situation_without_dates_does_not_require_a_start_date():
    today = date(2026, 11, 30)

    # Without a declared period, the system must not invent a facts date.
    # It can still analyze the question against current law.
    assert _case_law_reference_date(None, None, True, today) is None
    assert _analysis_mode("PERSONAL_CASE", False) == "PERSONAL_CASE_WITHOUT_FACTS_DATE"
