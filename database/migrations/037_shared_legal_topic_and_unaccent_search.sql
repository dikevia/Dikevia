-- Normalize accents consistently when indexing and querying the national legal corpus.
BEGIN;
CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA public;

CREATE OR REPLACE FUNCTION legal_chunks_set_search_vector()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
  NEW.search_vector := to_tsvector(
    'french',
    public.unaccent(coalesce(NEW.anchor, '') || ' ' || coalesce(NEW.content, ''))
  );
  RETURN NEW;
END;
$$;

-- Rebuild existing rows so the index and query normalization are identical.
UPDATE legal_chunks
SET search_vector = to_tsvector(
  'french',
  public.unaccent(coalesce(anchor, '') || ' ' || coalesce(content, ''))
);

COMMIT;
