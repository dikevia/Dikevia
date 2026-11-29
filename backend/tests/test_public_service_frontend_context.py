from pathlib import Path


def test_fpe_fph_chat_can_capture_specific_employer_context():
    html = (Path(__file__).resolve().parents[2] / "frontend/index.html").read_text(encoding="utf-8")

    assert 'id="askEmployerDetailsField"' in html
    assert 'id="askEmployerDetails"' in html
    assert "versant.value!=='FPT'" in html
    assert "selectedPublicService=saved.public_service" in html
    assert "Ex. ministère de l’Intérieur, rectorat, préfecture" in html
    assert "Ex. CHU, centre hospitalier, établissement public de santé" in html
    assert "const employer=overrideCollectivity?.name||" in html
    assert "$('#askEmployerDetails')?.value.trim()||selectedEmployerName" in html


def test_chat_history_preserves_custom_employer_label():
    html = (Path(__file__).resolve().parents[2] / "frontend/index.html").read_text(encoding="utf-8")
    assert "employerLabels[extra.employer]||extra.employer||''" in html


def test_juris_allows_per_question_collectivity_override_without_changing_saved_profile():
    html = (Path(__file__).resolve().parents[2] / "frontend/index.html").read_text(encoding="utf-8")
    assert "availableCollectivities=Array.isArray(profile.collectivities)?profile.collectivities:[]" in html
    assert "async function ensurePublicServiceSelection(force=false)" in html
    assert "if(profile.configured&&!force)" in html
    assert "await ensurePublicServiceSelection(true)" in html
    assert "Ne pas consulter de documents locaux pour cette question" in html
    assert "const override=$('#askEmployer')?.value||''" in html
    assert "detailsField.classList.toggle('hidden',selectedPublicService==='FPT')" in html
    assert "$('#askEmployerDetails')?.value.trim()||selectedEmployerName" in html
    assert "collectivity_id:collectivityId" in html
