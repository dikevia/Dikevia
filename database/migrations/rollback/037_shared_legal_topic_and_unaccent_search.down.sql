-- Restore the previous accent-sensitive lexical index behavior.
BEGIN;
CREATE OR REPLACE FUNCTION legal_chunks_set_search_vector()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
  NEW.search_vector := to_tsvector(
    'french',
    coalesce(NEW.anchor, '') || ' ' || coalesce(NEW.content, '')
  );
  RETURN NEW;
END;
$$;

UPDATE legal_chunks
SET search_vector = to_tsvector(
  'french',
  coalesce(anchor, '') || ' ' || coalesce(content, '')
);
COMMIT;
