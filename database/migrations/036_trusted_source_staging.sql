BEGIN;

-- User-supplied trusted-source documents may be indexed in non-production
-- staging without falsely asserting that an antivirus scan ran. The actual
-- scan state remains NOT_SCANNED; provenance is recorded in documents.validation_note.
-- No schema relaxation is required: NOT_SCANNED is already an allowed state.

COMMIT;
