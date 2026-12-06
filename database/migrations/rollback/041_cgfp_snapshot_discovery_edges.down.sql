-- Withdraw CGFP-specific discovery authorization without deleting citation rows.
-- The original migration 040 policies and grants remain intact.
BEGIN;
DROP POLICY IF EXISTS legal_version_citations_cgfp_ingest ON legal_version_citations;
DROP POLICY IF EXISTS legal_version_citations_cgfp_read ON legal_version_citations;
COMMIT;
