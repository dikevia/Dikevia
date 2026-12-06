-- Metadata-only discovery edges for the identified CGFP snapshot.
-- Does not change the source registry, version status or legal claim eligibility.
BEGIN;
CREATE POLICY legal_version_citations_cgfp_read ON legal_version_citations
FOR SELECT TO cfdt_juris_app, cfdt_juris_ingest
USING (
    target_kind = 'CGFP_ARTICLE'
    AND EXISTS (
        SELECT 1
        FROM legal_document_versions v
        JOIN legal_documents d ON d.id=v.document_id
        JOIN legal_source_registry sr ON sr.source_key=d.source_key
        WHERE v.id=origin_version_id AND v.text_sha256=origin_text_sha256
          AND v.full_text <> ''
          AND d.source_type='CGFP_SNAPSHOT' AND d.source_key='CGFP_SNAPSHOT'
          AND sr.metadata_ingestion_allowed
          AND d.raw_metadata->>'owner_trust_status'='TRUSTED_BY_PROJECT_OWNER'
          AND d.raw_metadata->>'snapshot_sha256'='4752c5a89453b53784bd074d427dfca9253b161369eb960f0082757dbd12d113'
          AND v.raw_payload->>'snapshot_sha256'=d.raw_metadata->>'snapshot_sha256'
          AND v.raw_payload->>'article'=d.raw_metadata->>'article'
          AND d.raw_metadata->>'article' <> target_key
          AND coalesce(d.raw_metadata->>'private_test_only','false')='false'
          AND coalesce(v.raw_payload->>'private_test_only','false')='false'
          AND EXISTS (
              SELECT 1 FROM legal_documents target
              WHERE target.source_type='CGFP_SNAPSHOT'
                AND target.source_key='CGFP_SNAPSHOT'
                AND target.raw_metadata->>'snapshot_sha256'=d.raw_metadata->>'snapshot_sha256'
                AND target.raw_metadata->>'article'=target_key
                AND coalesce(target.raw_metadata->>'private_test_only','false')='false'
          )
    )
);
CREATE POLICY legal_version_citations_cgfp_ingest ON legal_version_citations
FOR INSERT TO cfdt_juris_ingest
WITH CHECK (
    target_kind = 'CGFP_ARTICLE'
    AND EXISTS (
        SELECT 1
        FROM legal_document_versions v
        JOIN legal_documents d ON d.id=v.document_id
        JOIN legal_source_registry sr ON sr.source_key=d.source_key
        WHERE v.id=origin_version_id AND v.text_sha256=origin_text_sha256
          AND v.full_text <> ''
          AND d.source_type='CGFP_SNAPSHOT' AND d.source_key='CGFP_SNAPSHOT'
          AND sr.metadata_ingestion_allowed
          AND d.raw_metadata->>'owner_trust_status'='TRUSTED_BY_PROJECT_OWNER'
          AND d.raw_metadata->>'snapshot_sha256'='4752c5a89453b53784bd074d427dfca9253b161369eb960f0082757dbd12d113'
          AND v.raw_payload->>'snapshot_sha256'=d.raw_metadata->>'snapshot_sha256'
          AND v.raw_payload->>'article'=d.raw_metadata->>'article'
          AND d.raw_metadata->>'article' <> target_key
          AND coalesce(d.raw_metadata->>'private_test_only','false')='false'
          AND coalesce(v.raw_payload->>'private_test_only','false')='false'
          AND EXISTS (
              SELECT 1 FROM legal_documents target
              WHERE target.source_type='CGFP_SNAPSHOT'
                AND target.source_key='CGFP_SNAPSHOT'
                AND target.raw_metadata->>'snapshot_sha256'=d.raw_metadata->>'snapshot_sha256'
                AND target.raw_metadata->>'article'=target_key
                AND coalesce(target.raw_metadata->>'private_test_only','false')='false'
          )
    )
);
COMMIT;
