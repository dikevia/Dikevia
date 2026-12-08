-- Restore the legacy constraint only when existing records satisfy it.
-- PostgreSQL validates both constraints in this transaction. If an OCR-specific
-- state has been stored, the rollback fails atomically: no record is changed.
BEGIN;
ALTER TABLE public.document_text
    DROP CONSTRAINT document_text_extraction_status_check,
    ADD CONSTRAINT document_text_extraction_status_check CHECK (extraction_status IN (
        'EXTRACTED','NO_TEXT','ENCRYPTED','TOO_LARGE_TO_EXTRACT','FAILED','UNSUPPORTED'
    ));
ALTER TABLE public.personal_documents
    DROP CONSTRAINT personal_documents_extraction_status_check,
    ADD CONSTRAINT personal_documents_extraction_status_check CHECK (extraction_status IN (
        'EXTRACTED','NO_TEXT','ENCRYPTED','TOO_LARGE_TO_EXTRACT','FAILED','UNSUPPORTED'
    ));
COMMIT;
