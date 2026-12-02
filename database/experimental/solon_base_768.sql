-- Experimental Solon Base 0.1 storage, isolated from the existing MiniLM index.
-- Apply only to the already existing corpus staging branch after checking free quota.
-- Additive, idempotent; no application runtime dependency or grants expansion.
BEGIN;
SET LOCAL lock_timeout='3s';
SET LOCAL statement_timeout='30s';
DO $guard$
BEGIN
    IF (SELECT marker FROM public.dikevia_staging_guard) IS DISTINCT FROM
        'br-billowing-haze-bd5a1cns' THEN
        RAISE EXCEPTION 'Solon pilot is staging-only';
    END IF;
END $guard$;
ALTER TABLE public.legal_chunks
    ADD COLUMN IF NOT EXISTS embedding_solon_768 vector(768),
    ADD COLUMN IF NOT EXISTS embedding_solon_revision text,
    ADD COLUMN IF NOT EXISTS embedding_solon_content_sha256 text,
    ADD COLUMN IF NOT EXISTS embedding_solon_updated_at timestamptz;
DO $guard$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname='legal_chunks_solon_pilot_check'
          AND conrelid='public.legal_chunks'::regclass
    ) THEN
        ALTER TABLE public.legal_chunks
            ADD CONSTRAINT legal_chunks_solon_pilot_check CHECK (
                (embedding_solon_768 IS NULL AND embedding_solon_revision IS NULL
                    AND embedding_solon_content_sha256 IS NULL AND embedding_solon_updated_at IS NULL)
                OR
                (embedding_solon_768 IS NOT NULL AND embedding_solon_revision IS NOT NULL
                    AND embedding_solon_revision='OrdalieTech/Solon-embeddings-base-0.1@d9cfe58bd70941b8642f2b97c5949041dc829d08:normalized-direct-v1'
                    AND embedding_solon_content_sha256 IS NOT NULL
                    AND embedding_solon_content_sha256 ~ '^[0-9a-f]{64}$'
                    AND embedding_solon_updated_at IS NOT NULL
                    AND content_kind='FULL_TEXT'
                    AND vector_dims(embedding_solon_768)=768)
            );
    END IF;
END $guard$;
CREATE INDEX IF NOT EXISTS legal_chunks_embedding_solon_768_hnsw
    ON public.legal_chunks USING hnsw (embedding_solon_768 vector_cosine_ops)
    WHERE embedding_solon_768 IS NOT NULL;
COMMIT;
