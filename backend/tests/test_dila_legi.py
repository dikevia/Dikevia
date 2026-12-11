from datetime import date

import pytest

from app.dila_legi import ARCHIVE_BASE, SOURCE_KEY, article_record
from app.legal_corpus import is_verified_stored_normative_version, resolve_legal_source_key, temporal_status

IDENTITY = "LEGIARTI000000000001"
ARCHIVE = "LEGI_20261203-215001.tar.gz"
MEMBER = f"legi/global/article/{IDENTITY}.xml"
CHECKED_ON = date(2026, 12, 4)
PASSAGE = "Le congé est accordé dans les conditions fixées au présent article."


def xml(state="VIGUEUR", end="2999-01-01", link_state=None):
    return f"""
    <ARTICLE><META><META_COMMUN><ID>{IDENTITY}</ID><ORIGINE>LEGI</ORIGINE></META_COMMUN>
      <META_SPEC><META_ARTICLE><NUM>1</NUM><ETAT>{state}</ETAT>
      <DATE_DEBUT>2026-01-01</DATE_DEBUT><DATE_FIN>{end}</DATE_FIN><TYPE>AUTONOME</TYPE>
      </META_ARTICLE></META_SPEC></META>
      <CONTEXTE><TEXTE cid="LEGITEXT000000000001" nature="DECRET" num="88-145">
      <TITRE_TXT>Décret n° 88-145 concernant les agents contractuels territoriaux</TITRE_TXT>
      </TEXTE></CONTEXTE>
      <VERSIONS><VERSION><LIEN_ART id="{IDENTITY}" debut="2026-01-01" fin="{end}" etat="{link_state or state}"/>
      </VERSION></VERSIONS>
      <BLOC_TEXTUEL><CONTENU><p>{PASSAGE}</p></CONTENU></BLOC_TEXTUEL>
      <LIENS><LIEN typelien="MODIFICATION" sens="cible" id="LEGIARTI000000000002"/></LIENS>
    </ARTICLE>""".encode()


def record(**kwargs):
    row = article_record(xml(**kwargs), MEMBER, ARCHIVE, CHECKED_ON)
    row["raw_version_payload"]["archive_sha256"] = "a" * 64
    return row


def test_legi_import_keeps_exact_temporal_lineage_and_official_uri():
    row = record(state="MODIFIE", end="2026-12-03")
    assert row["source_id"] == row["source_version_id"] == IDENTITY
    assert row["official_url"].endswith("/loda/article_lc/" + IDENTITY)
    assert row["valid_to"] == date(2026, 12, 2)
    assert row["raw_version_payload"]["end_exclusive"] == "2026-12-03"
    assert row["raw_version_payload"]["references"][0]["id"] == "LEGIARTI000000000002"
    assert resolve_legal_source_key(row) == SOURCE_KEY


@pytest.mark.parametrize("requested,end,state,link_state,expected", [
    (date(2026, 12, 4), "2999-01-01", "VIGUEUR", None, "IN_FORCE_ON_REQUESTED_DATE"),
    (date(2026, 12, 5), "2999-01-01", "VIGUEUR", None, "TEMPORAL_SCOPE_INCOMPLETE"),
    (date(2026, 12, 2), "2026-12-03", "ABROGE", None, "IN_FORCE_ON_REQUESTED_DATE"),
    (date(2026, 12, 3), "2026-12-03", "ABROGE", None, "NO_LONGER_IN_FORCE"),
    (date(2026, 12, 4), "2999-01-01", "VIGUEUR", "MODIFIE", "TEMPORAL_SCOPE_INCOMPLETE"),
])
def test_legi_temporal_status_requires_consistent_dates_and_feed_coverage(requested, end, state, link_state, expected):
    row = record(end=end, state=state, link_state=link_state)
    status = temporal_status(row["valid_from"], row["valid_to"], requested, row["document_kind"],
                             raw_payload=row["raw_version_payload"], version_status=row["version_status"],
                             source_version_id=row["source_version_id"])
    assert status == expected


def test_hash_and_origin_are_required_for_normative_admission():
    row = {
        **record(), "source_registry_status": "VERIFIED", "source_full_text_ingestion_allowed": True,
        "official_source": True, "content_kind": "FULL_TEXT", "temporal_status": "IN_FORCE_ON_REQUESTED_DATE",
        "citation_integrity": {"valid": True, "text_hash_verified": True,
                               "verification_scope": "SOURCE_ID_AND_STORED_VERSION",
                               "dila_legi_provenance_verified": True},
    }
    assert row["raw_version_payload"]["archive_url"] == ARCHIVE_BASE + ARCHIVE
    assert is_verified_stored_normative_version(row)
    for check in ("text_hash_verified", "dila_legi_provenance_verified"):
        assert not is_verified_stored_normative_version(
            {**row, "citation_integrity": {**row["citation_integrity"], check: False}}
        )


def test_legi_refuses_mismatched_member_identity():
    with pytest.raises(ValueError, match="origine"):
        article_record(xml(), "legi/global/article/LEGIARTI000000000002.xml", ARCHIVE, CHECKED_ON)


def test_local_legi_can_support_a_claim_during_official_search_outage():
    from app.legal_assurance import validate_claim_evidence
    from app.legal_corpus import clean_text
    from app.orchestrator import _classify_permanent_source_scope

    row = record()
    passage = clean_text(row["full_text"])
    row.update(
        source_registry_status="VERIFIED", source_full_text_ingestion_allowed=True,
        official_source=True, content_kind="FULL_TEXT", temporal_status="IN_FORCE_ON_REQUESTED_DATE",
        citation_integrity={"valid": True, "text_hash_verified": True,
                            "verification_scope": "SOURCE_ID_AND_STORED_VERSION",
                            "dila_legi_provenance_verified": True},
        excerpt=passage, full_text=passage, research_axis_relevant=True,
    )
    scope = _classify_permanent_source_scope(row, "FPT", agent_status="CONTRACTUEL_EXPLICIT")
    row.update(public_service_scope=scope["scope"], analysis_eligible=scope["analysis_eligible"], claim_eligible=scope["claim_eligible"])
    generated = {"claims": [{"text": passage, "quote": passage, "source_id": row["source_id"]}]}
    assert validate_claim_evidence(generated, [row])["valid"]
    assert not validate_claim_evidence(generated, [{
        **row, "citation_integrity": {**row["citation_integrity"], "dila_legi_provenance_verified": False}
    }])["valid"]
    row["temporal_status"] = "TEMPORAL_SCOPE_INCOMPLETE"
    assert not validate_claim_evidence(generated, [row])["valid"]


def test_tpt_exact_discovery_retrieves_the_statutory_framework():
    from app.orchestrator import _indexed_research_queries

    question = "Comment demander un temps partiel thérapeutique en mairie ?"
    assert _indexed_research_queries(question, "FPT", [question])[0].endswith("article L823-1")


def test_archive_chain_does_not_certify_an_unprocessed_day(monkeypatch):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    from import_dila_legi import archive_chain

    files = '<a href="Freemium_legi_global_20261201-140000.tar.gz">global</a>'
    files += '<a href="LEGI_20261203-215001.tar.gz">update</a>'
    with pytest.raises(ValueError, match="2026-12-02"):
        archive_chain(files, CHECKED_ON)
    files += '<a href="LEGI_20261202-212925.tar.gz">update</a>'
    assert archive_chain(files, CHECKED_ON) == [
        "Freemium_legi_global_20261201-140000.tar.gz",
        "LEGI_20261202-212925.tar.gz",
        "LEGI_20261203-215001.tar.gz",
    ]


def test_conflicting_xml_copies_do_not_become_evidence(monkeypatch):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    from import_dila_legi import make_records

    divergent = xml().replace(PASSAGE.encode(), b"Une autre version du texte pour le meme identifiant.")
    second_id = "LEGIARTI000000000003"
    second = xml().replace(IDENTITY.encode(), second_id.encode())
    selection = {
        "original": (MEMBER, ARCHIVE, xml()),
        "copy": (MEMBER, ARCHIVE, divergent),
        "independent": (f"legi/global/article/{second_id}.xml", ARCHIVE, second),
    }
    rejected = set()
    rows = make_records(selection, CHECKED_ON, conflicts=rejected)
    assert [row["source_version_id"] for row in rows] == [second_id]
    assert rejected == {IDENTITY}


def test_archive_replacement_outside_manifest_withdraws_stale_selection(monkeypatch):
    import io
    import tarfile
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    from import_dila_legi import member_key, update_selection

    selection = {member_key(MEMBER): (MEMBER, ARCHIVE, xml())}
    replacement = xml().replace(b'num="88-145"', b'num="9999-999"')
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        info = tarfile.TarInfo(MEMBER)
        info.size = len(replacement)
        archive.addfile(info, io.BytesIO(replacement))
    stream.seek(0)
    update_selection(stream, ARCHIVE, selection)
    assert selection == {}


def test_manifest_ignores_numbers_from_links_to_other_instruments(monkeypatch):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    from import_dila_legi import is_prioritized_xml

    unrelated = xml().replace(b'num="88-145"', b'num="9999-999"')
    cross_reference = unrelated.replace(b"<LIEN_ART ", b'<LIEN_ART num="2020-592" ', 1)
    assert not is_prioritized_xml(cross_reference)
    assert is_prioritized_xml(xml().replace(b'num="88-145"', b'num="2020-592"'))


def test_xml_attribute_order_is_not_a_legal_divergence(monkeypatch):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    from import_dila_legi import make_records

    original = xml()
    reordered = original.replace(b'nature="DECRET" num="88-145"', b'num="88-145" nature="DECRET"')
    assert original != reordered
    selection = {"a": (MEMBER, ARCHIVE, original), "b": (MEMBER, ARCHIVE, reordered)}
    rejected = set()
    rows = make_records(selection, CHECKED_ON, conflicts=rejected)
    assert len(rows) == 1
    assert rejected == set()
    assert rows[0]["raw_version_payload"]["xml_sha256"] in {
        __import__("hashlib").sha256(original).hexdigest(),
        __import__("hashlib").sha256(reordered).hexdigest(),
    }


def test_xml_state_difference_remains_quarantined(monkeypatch):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    from import_dila_legi import make_records

    second_id = "LEGIARTI000000000003"
    selection = {
        "a": (MEMBER, ARCHIVE, xml(state="ABROGE", end="2026-12-03")),
        "b": (MEMBER, ARCHIVE, xml(state="ABROGE_DIFF", end="2026-12-03")),
        "c": (f"legi/global/article/{second_id}.xml", ARCHIVE, xml().replace(IDENTITY.encode(), second_id.encode())),
    }
    rejected = set()
    assert [r["source_version_id"] for r in make_records(selection, CHECKED_ON, conflicts=rejected)] == [second_id]
    assert rejected == {IDENTITY}


def test_legi_checkpoint_resumes_exact_prefix_and_rebuilds_on_baseline_change(monkeypatch, tmp_path):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    from import_dila_legi import load_checkpoint, save_checkpoint, member_key

    baseline = "Freemium_legi_global_20261201-140000.tar.gz"
    chain = [baseline, ARCHIVE]
    selection = {member_key(MEMBER): (MEMBER, baseline, xml())}
    path = tmp_path / "checkpoint.json"
    save_checkpoint(path, selection, {baseline: "a" * 64})
    assert load_checkpoint(path, chain) == (selection, {baseline: "a" * 64}, 1)
    assert load_checkpoint(path, ["Freemium_legi_global_20261204-140000.tar.gz"]) == ({}, {}, 0)


def test_legi_checkpoint_rejects_damaged_xml(monkeypatch, tmp_path):
    import json
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    from import_dila_legi import load_checkpoint, save_checkpoint, member_key

    path = tmp_path / "checkpoint.json"
    key = member_key(MEMBER)
    save_checkpoint(path, {key: (MEMBER, ARCHIVE, xml())}, {ARCHIVE: "a" * 64})
    data = json.loads(path.read_text())
    data["selection"][key][3] = "b" * 64
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="incohérent"):
        load_checkpoint(path, [ARCHIVE])


@pytest.mark.parametrize("cid,number", [
    ("LEGITEXT000006064760", "85-1250"),
    ("LEGITEXT000006065048", "85-603"),
    ("LEGITEXT000005817645", "2004-777"),
    ("JORFTEXT000000690444", "85-1250"),
    ("JORFTEXT000000700869", "85-603"),
    ("JORFTEXT000000235453", "2004-777"),
    ("JORFTEXT000000516400", "85-397"),
    ("JORFTEXT000000884830", "86-442"),
    ("JORFTEXT000000521836", "87-602"),
    ("JORFTEXT000000871608", "88-145"),
    ("JORFTEXT000000335719", "89-677"),
    ("JORFTEXT000000718718", "91-298"),
    ("JORFTEXT000000446192", "2004-878"),
    ("JORFTEXT000028965911", "2014-513"),
    ("JORFTEXT000041894324", "2020-592"),
    ("JORFTEXT000043492190", "2021-571"),
    ("JORFTEXT000054570030", "2026-705"),
])
def test_manifest_recovers_exact_instrument_with_missing_number(monkeypatch, cid, number):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    from import_dila_legi import is_prioritized_xml, make_records

    candidate = xml().replace(b"LEGITEXT000000000001", cid.encode()).replace(
        b'num="88-145"', b'num=""').replace(
        "Décret n° 88-145 concernant les agents contractuels territoriaux".encode(),
        f"Décret n° {number} relatif à la fonction publique territoriale".encode())
    assert is_prioritized_xml(candidate)
    rows = make_records({"article": (MEMBER, ARCHIVE, candidate)}, CHECKED_ON)
    assert rows[0]["official_number"] == number
    assert rows[0]["raw_metadata"]["instrument_id"] == cid
    contradictory = candidate.replace(b'num=""', b'num="9999-999"')
    assert not is_prioritized_xml(contradictory)
    other_number = "85-1250" if number == "88-145" else "88-145"
    wrong_manifest_number = candidate.replace(b'num=""', f'num="{other_number}"'.encode())
    assert not is_prioritized_xml(wrong_manifest_number)
    unrelated = candidate.replace(cid.encode(), b"LEGITEXT000000000001").replace(
        b"<LIEN_ART ", b'<LIEN_ART cid="' + cid.encode() + b'" ', 1)
    assert not is_prioritized_xml(unrelated)


def test_cgfp_preview_is_scoped_to_own_article_and_instrument(monkeypatch):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    from import_dila_legi import is_prioritized_xml, make_records

    candidate = (xml().replace(b"<NUM>1</NUM>", b"<NUM>L. 712-1</NUM>")
                 .replace(b'cid="LEGITEXT000000000001" nature="DECRET" num="88-145"',
                          b'cid="LEGITEXT000044416551" nature="CODE"')
                 .replace("<TITRE_TXT>Décret n° 88-145 concernant les agents contractuels territoriaux</TITRE_TXT>".encode(), b"<TITRE_TXT>CGFP</TITRE_TXT>"))
    assert is_prioritized_xml(candidate, cgfp_preview_prefix=7)
    assert not is_prioritized_xml(candidate, cgfp_preview_prefix=5)
    assert not is_prioritized_xml(candidate)
    assert not is_prioritized_xml(xml(), cgfp_preview_prefix=7)
    wrong_code = candidate.replace(b'cid="LEGITEXT000044416551"', b'cid="LEGITEXT000000000001"')
    assert not is_prioritized_xml(wrong_code, cgfp_preview_prefix=7)
    cross_reference = candidate.replace(b"<NUM>L. 712-1</NUM>", b"<NUM>L. 512-1</NUM>")
    cross_reference = cross_reference.replace(b"<LIENS>", b"<LIENS><LIEN num=\"L712-1\"/>")
    assert not is_prioritized_xml(cross_reference, cgfp_preview_prefix=7)
    rows = make_records({"selected": (MEMBER, ARCHIVE, candidate)}, CHECKED_ON, cgfp_preview_prefix=7)
    assert len(rows) == 1
    assert rows[0]["raw_metadata"]["instrument_id"] == "LEGITEXT000044416551"


def test_cgfp_preview_checkpoint_cannot_reenter_regular_import(monkeypatch, tmp_path):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    from import_dila_legi import checkpoint_policy, load_checkpoint, save_checkpoint

    assert len({checkpoint_policy(), checkpoint_policy(cgfp_preview_prefix=5),
                checkpoint_policy(cgfp_preview_prefix=7)}) == 3
    path = tmp_path / "preview.json"
    save_checkpoint(path, {}, {ARCHIVE: "a" * 64}, cgfp_preview_prefix=7)
    assert load_checkpoint(path, [ARCHIVE]) == ({}, {}, 0)
    assert load_checkpoint(path, [ARCHIVE], cgfp_preview_prefix=5) == ({}, {}, 0)
    assert load_checkpoint(path, [ARCHIVE], cgfp_preview_prefix=7) == ({}, {ARCHIVE: "a" * 64}, 1)


@pytest.mark.parametrize("forbidden_flag", ["--apply", "--embed"])
def test_cgfp_preview_refuses_database_or_embedding_actions_before_network(monkeypatch, tmp_path, forbidden_flag):
    import sys
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import import_dila_legi

    def unexpected_network(*args, **kwargs):
        pytest.fail("The rejected command must not access the network.")

    monkeypatch.setattr(import_dila_legi, "urlopen", unexpected_network)
    monkeypatch.setattr(sys, "argv", ["import_dila_legi.py", "--out", str(tmp_path / "out.json"),
                                      "--cgfp-preview-prefix", "7", forbidden_flag])
    with pytest.raises(SystemExit) as exc:
        import_dila_legi.main()
    assert exc.value.code == 2


@pytest.mark.parametrize("as_json", [True, False])
def test_decode_reuses_version_payload_for_temporal_and_provenance_checks(monkeypatch, as_json):
    import json
    from types import SimpleNamespace
    from app import legal_corpus

    imported = record()
    payload = imported["raw_version_payload"]
    metadata = {"article": "1"}
    calls = []

    def loads(value):
        calls.append(value)
        return json.loads(value)

    monkeypatch.setattr(legal_corpus, "json", SimpleNamespace(loads=loads))
    row = {
        **imported, "raw_payload": json.dumps(payload) if as_json else payload,
        "raw_metadata": json.dumps(metadata) if as_json else metadata,
        "content": PASSAGE, "full_text": PASSAGE,
        "text_sha256": legal_corpus.sha256_text(PASSAGE),
        "content_kind": "FULL_TEXT", "source_status": "OFFICIAL_XML_IMPORTED",
    }
    result, = legal_corpus._decode_legal_search_rows([row], CHECKED_ON, None)
    assert result["temporal_status"] == "IN_FORCE_ON_REQUESTED_DATE"
    assert result["citation_integrity"]["dila_legi_provenance_verified"] is True
    assert result["citation_integrity"]["text_hash_verified"] is True
    assert result["raw_metadata"] == metadata
    assert result["excerpt"] == PASSAGE
    assert "raw_payload" not in result
    assert calls == ([row["raw_payload"], row["raw_metadata"]] if as_json else [])


@pytest.mark.parametrize("payload", ["invalid JSON", "[]", "123", '"text"', "null", [], None])
def test_non_object_version_payload_cannot_verify_dila_provenance(payload):
    from app import legal_corpus

    imported = record()
    row = {
        **imported, "raw_payload": payload,
        "raw_metadata": payload, "valid_from": None, "valid_to": None,
        "content": PASSAGE, "full_text": PASSAGE,
        "text_sha256": legal_corpus.sha256_text(PASSAGE),
        "content_kind": "FULL_TEXT", "source_status": "OFFICIAL_XML_IMPORTED",
    }
    result, = legal_corpus._decode_legal_search_rows([row], CHECKED_ON, None)
    assert result["temporal_status"] == "TEMPORAL_SCOPE_INCOMPLETE"
    assert result["citation_integrity"]["dila_legi_provenance_verified"] is False
    assert legal_corpus.is_verified_stored_normative_version(result) is False
    assert result["raw_metadata"] == {}
