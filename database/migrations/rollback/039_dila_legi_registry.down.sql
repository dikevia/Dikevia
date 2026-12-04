BEGIN;
DELETE FROM legal_source_registry WHERE source_key='DILA_LEGI_OPEN_DATA'
    AND NOT EXISTS (SELECT 1 FROM legal_documents WHERE source_key='DILA_LEGI_OPEN_DATA');
COMMIT;
