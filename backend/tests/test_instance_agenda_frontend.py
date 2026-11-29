from pathlib import Path


def test_instance_preparation_separates_context_and_agenda_and_sends_both():
    html = (Path(__file__).parents[2] / "frontend/index.html").read_text(encoding="utf-8")

    assert 'id="instanceObject"' in html
    assert 'id="instanceAgenda"' in html
    assert "OBJET ET CONTEXTE :" in html
    assert "ORDRE DU JOUR :" in html
    assert r".join('\\n\\n')" in html
    assert "objet.length>12000" in html
    assert "Préparer la fiche" in html
