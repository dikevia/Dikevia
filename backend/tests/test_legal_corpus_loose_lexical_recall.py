from datetime import date

import pytest

from app.legal_corpus import search_legal_corpus


class CaptureConn:
    def __init__(self):
        self.query = None
        self.args = None

    async def fetch(self, query, *args):
        self.query = query
        self.args = args
        return []


@pytest.mark.asyncio
async def test_legal_corpus_keeps_strict_query_and_adds_or_lexical_fallback():
    conn = CaptureConn()

    await search_legal_corpus(
        conn,
        "J ai une reconnaissance rqth puis je demander l amenagement de mon poste",
        date(2026, 12, 1),
    )

    assert "websearch_to_tsquery('french',public.unaccent($1)) AS original_query" in conn.query
    assert "to_tsquery('french', array_to_string(" in conn.query
    assert "AS loose_query" in conn.query
    assert "c.search_vector @@ st.original_query" in conn.query
    assert "c.search_vector @@ st.loose_query" in conn.query
    assert "c.search_vector @@ st.expansion_query" in conn.query
    assert "0.65 * ts_rank_cd(c.search_vector,st.loose_query, 1)" in conn.query
    assert "c.content_kind='FULL_TEXT'" in conn.query
    assert "WHEN anchor ~ '^page:[0-9]+$'" in conn.query
    assert "selected_chunks.page_start,selected_chunks.page_end" in conn.query
    # Private test documents are excluded in both lexical and vector paths.
    assert conn.query.count("current_setting('app.private_cig_corpus',true) = 'on'") == 2
    assert conn.args[0].startswith("J ai une reconnaissance rqth")


@pytest.mark.asyncio
async def test_explicit_rqth_research_filters_broad_or_and_vector_results_by_disability():
    conn = CaptureConn()
    await search_legal_corpus(
        conn,
        "J ai une reconnaissance RQTH puis je demander l amenagement de mon poste",
        date(2026, 12, 1),
        query_embedding=[1.0] + [0.0] * 383,
    )
    assert "AS topic_anchor_query" in conn.query
    assert "rqth | handicap | handicape" in conn.query
    # Lexical anchors constrain lexical recall only; vector recall stays independent.
    assert conn.query.count("c.search_vector @@ st.topic_anchor_query") == 1
    vector_sql = conn.query.split("), vector_ranked AS (", 1)[1].split("), candidate_scores AS (", 1)[0]
    assert "topic_anchor_query" not in vector_sql
    assert "private_test_only" in vector_sql
    assert "v.valid_from" in vector_sql and "v.valid_to" in vector_sql
    assert "st.topic_anchor_query IS NULL" in conn.query
    # The initial question, its curated expansion, and query vector stay intact.
    assert conn.args[0].startswith("J ai une reconnaissance RQTH")
    assert conn.args[3].startswith("[1.00000000,")
    assert conn.args[5] is None


@pytest.mark.asyncio
async def test_corpus_prioritizes_complete_legal_expressions_without_source_bonuses():
    conn = CaptureConn()
    await search_legal_corpus(
        conn, "Je reprends en temps partiel thérapeutique après un CITIS", date(2026, 12, 4)
    )
    assert '"temps partiel therapeutique"' in conn.args[6]
    assert "WITH search_terms AS MATERIALIZED (" in conn.query
    assert "AND c.search_vector @@ st.title_query" in conn.query
    assert "PARTITION BY version_id" in conn.query
    assert "FROM lexical_passages WHERE passage_rank=1" in conn.query
    assert "r.candidate_rank<=120 AND p.passage_rank<=2" in conn.query


@pytest.mark.asyncio
async def test_dotted_acronym_reuses_lexical_expansion_and_topic_anchor():
    conn = CaptureConn()
    await search_legal_corpus(conn, "R.Q.T.H. et adaptation du poste", date(2026, 12, 4))
    assert conn.args[0] == "RQTH et adaptation du poste"
    assert "handicap" in conn.args[1]


@pytest.mark.asyncio
async def test_exact_cgfp_title_does_not_spend_lexical_budget_on_unrelated_articles():
    conn = CaptureConn()
    await search_legal_corpus(
        conn, "Code général de la fonction publique — article L822-3", date(2026, 12, 4), limit=4,
    )
    assert conn.args == ("Code général de la fonction publique — article L822-3", date(2026, 12, 4), 4, None)
    assert "lower(public.unaccent(btrim(d.title))) = lower(public.unaccent($1))" in conn.query
    assert "lexical_candidates" not in conn.query
    assert "vector_ranked" not in conn.query
    assert "EXISTS (SELECT 1 FROM legal_chunks" in conn.query
    assert "c.content_kind='FULL_TEXT'" in conn.query
    assert "v.valid_from" in conn.query and "v.valid_to" in conn.query
    assert "current_setting('app.private_cig_corpus',true) = 'on'" in conn.query
    await search_legal_corpus(conn, "congé maladie rémunération", date(2026, 12, 4))
    assert conn.args[8] is False
    assert "LEFT JOIN exact_documents exact ON exact.id=d.id" in conn.query


@pytest.mark.asyncio
async def test_trial_disables_only_lexical_topic_anchor():
    conn = CaptureConn()
    question = "Je souhaite un aménagement RQTH"
    await search_legal_corpus(conn, question, date(2026, 12, 9))
    baseline_sql, baseline_args = conn.query, conn.args
    assert baseline_args[-1] is False

    await search_legal_corpus(conn, question, date(2026, 12, 9), disable_topic_anchor=True)
    assert conn.query == baseline_sql
    assert conn.args[:-1] == baseline_args[:-1]
    assert conn.args[-1] is True
    assert "CASE WHEN NOT $11::boolean" in conn.query
    assert conn.query.count("current_setting('app.private_cig_corpus',true) = 'on'") == 2
    assert "v.valid_from" in conn.query and "v.valid_to" in conn.query

    await search_legal_corpus(conn, "LEGIARTI000054087794", date(2026, 12, 9),
                              disable_topic_anchor=True)
    assert len(conn.args) == 4
    assert "d.source_id=$1" in conn.query
    assert "topic_anchor_query" not in conn.query


@pytest.mark.asyncio
async def test_family_hybrid_has_independent_candidate_lanes_in_one_bounded_read():
    conn = CaptureConn()
    vector = [1.0] + [0.0] * 383
    await search_legal_corpus(conn, "conditions de la disponibilité", date(2026, 12, 11),
                              query_embedding=vector, family_hybrid=True)
    assert "VALUES ('NORMATIVE'), ('CASELAW'), ('DOCUMENTARY')" in conn.query
    assert "CROSS JOIN LATERAL" in conn.query
    assert "r.candidate_rank<=40 AND p.passage_rank<=2" in conn.query
    assert "LIMIT 40) nearest" in conn.query
    assert "family_rank <= $3::int / 3" in conn.query
    assert conn.query.count("current_setting('app.private_cig_corpus',true) = 'on'") == 2

    await search_legal_corpus(conn, "conditions de la disponibilité", date(2026, 12, 11),
                              query_embedding=vector)
    assert "lane.family" not in conn.query
    assert "r.candidate_rank<=120 AND p.passage_rank<=2" in conn.query
