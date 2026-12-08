-- Preserve OCR provenance and failure states without modifying stored documents,
-- tenant policies, owner isolation, or legal evidence eligibility.
BEGIN;
ALTER TABLE public.document_text
    DROP CONSTRAINT document_text_extraction_status_check,
    ADD CONSTRAINT document_text_extraction_status_check CHECK (extraction_status IN (
        'EXTRACTED','NO_TEXT','ENCRYPTED','TOO_LARGE_TO_EXTRACT','FAILED','UNSUPPORTED',
        'OCR_EXTRACTED','OCR_FAILED','OCR_NO_TEXT','OCR_LIMIT','OCR_UNAVAILABLE',
        'PARTIAL_OCR_LIMIT','PARTIAL_OCR_UNAVAILABLE','IMAGE_TOO_LARGE'
    ));
ALTER TABLE public.personal_documents
    DROP CONSTRAINT personal_documents_extraction_status_check,
    ADD CONSTRAINT personal_documents_extraction_status_check CHECK (extraction_status IN (
        'EXTRACTED','NO_TEXT','ENCRYPTED','TOO_LARGE_TO_EXTRACT','FAILED','UNSUPPORTED',
        'OCR_EXTRACTED','OCR_FAILED','OCR_NO_TEXT','OCR_LIMIT','OCR_UNAVAILABLE',
        'PARTIAL_OCR_LIMIT','PARTIAL_OCR_UNAVAILABLE','IMAGE_TOO_LARGE'
    ));
COMMIT;
