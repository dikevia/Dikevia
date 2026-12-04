-- Shared upstream search quota; no tenant or user information.
BEGIN;
CREATE TABLE IF NOT EXISTS piste_search_cooldowns (
    environment text PRIMARY KEY,
    retry_at timestamptz NOT NULL
);
GRANT SELECT, INSERT, UPDATE ON piste_search_cooldowns TO cfdt_juris_app;
COMMIT;
