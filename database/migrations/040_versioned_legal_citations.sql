-- Version-specific, public discovery edges. Never establishes applicability.
-- Keep the existing document-level relation table unchanged.
BEGIN;

CREATE TABLE legal_version_citations (
    origin_version_id uuid NOT NULL REFERENCES legal_document_versions(id) ON DELETE CASCADE,
    origin_text_sha256 char(64) NOT NULL CHECK (origin_text_sha256 ~ '^[a-f0-9]{64}$'),
    target_kind text NOT NULL,
    target_key text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (origin_version_id, origin_text_sha256, target_kind, target_key),
    CHECK (length(target_key) <= 100),
    CHECK (
        (target_kind='CGFP_ARTICLE' AND target_key ~ '^[LRD][0-9]{3,4}-[0-9]+(-[0-9]+)*[A-Z]?$')
        OR (target_kind='OFFICIAL_ARTICLE_ID' AND target_key ~ '^LEGIARTI[0-9]{12}$')
        OR (target_kind='REGULATORY_ARTICLE' AND target_key ~ '^(décret|loi|ordonnance|arrêté) [0-9]{2,4}-[0-9]{1,5} article [0-9]{1,4}(-[0-9]{1,4})*( (bis|ter|quater))?$')
    )
);
CREATE INDEX legal_version_citations_target_idx ON legal_version_citations(target_kind,target_key);

-- RLS excludes stale hashes and any origin whose reuse policy has been withdrawn.
-- The table contains CITES discovery keys only, never raw passages or tenant data.
ALTER TABLE legal_version_citations ENABLE ROW LEVEL SECURITY;
ALTER TABLE legal_version_citations FORCE ROW LEVEL SECURITY;

CREATE POLICY legal_version_citations_read ON legal_version_citations
FOR SELECT TO cfdt_juris_app, cfdt_juris_ingest
USING (
    EXISTS (
        SELECT 1
        FROM legal_document_versions v
        JOIN legal_documents d ON d.id=v.document_id
        JOIN legal_source_registry sr ON sr.source_key=d.source_key
        WHERE v.id=origin_version_id AND v.text_sha256=origin_text_sha256
          AND v.full_text <> ''
          AND coalesce(d.raw_metadata->>'private_test_only','false')='false'
          AND coalesce(v.raw_payload->>'private_test_only','false')='false'
          AND sr.full_text_ingestion_allowed
          AND (sr.verification_status='VERIFIED' OR
               (sr.verification_status='CONDITIONAL' AND d.source_type='INSTITUTIONAL_GUIDANCE'))
          AND (d.source_type <> 'INSTITUTIONAL_GUIDANCE' OR
               (d.raw_metadata->>'source_registry_status' IN ('REUSE_APPROVED','APPROVED')
                AND d.raw_metadata->>'reuse_status' IN ('REUSE_APPROVED','APPROVED')))
    )
);
CREATE POLICY legal_version_citations_ingest ON legal_version_citations
FOR INSERT TO cfdt_juris_ingest
WITH CHECK (
    EXISTS (
        SELECT 1
        FROM legal_document_versions v
        JOIN legal_documents d ON d.id=v.document_id
        JOIN legal_source_registry sr ON sr.source_key=d.source_key
        WHERE v.id=origin_version_id AND v.text_sha256=origin_text_sha256
          AND v.full_text <> ''
          AND coalesce(d.raw_metadata->>'private_test_only','false')='false'
          AND coalesce(v.raw_payload->>'private_test_only','false')='false'
          AND sr.full_text_ingestion_allowed
          AND (sr.verification_status='VERIFIED' OR
               (sr.verification_status='CONDITIONAL' AND d.source_type='INSTITUTIONAL_GUIDANCE'))
          AND (d.source_type <> 'INSTITUTIONAL_GUIDANCE' OR
               (d.raw_metadata->>'source_registry_status' IN ('REUSE_APPROVED','APPROVED')
                AND d.raw_metadata->>'reuse_status' IN ('REUSE_APPROVED','APPROVED')))
    )
);
REVOKE ALL ON legal_version_citations FROM PUBLIC;
GRANT SELECT ON legal_version_citations TO cfdt_juris_app;
GRANT SELECT,INSERT ON legal_version_citations TO cfdt_juris_ingest;
COMMIT;
