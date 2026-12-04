BEGIN;
INSERT INTO legal_source_registry (
    source_key, display_name, source_type, authority_level, publisher,
    homepage_url, access_mode, license_name, license_url, reuse_basis,
    automated_fetch_allowed, metadata_ingestion_allowed, full_text_ingestion_allowed,
    commercial_reuse_allowed, verification_status, refresh_policy, notes
) VALUES (
    'DILA_LEGI_OPEN_DATA', 'Fonds LEGI — données ouvertes', 'LEGIFRANCE', 'PRIMARY_LAW', 'DILA',
    'https://echanges.dila.gouv.fr/OPENDATA/LEGI/', 'OPEN_DATA_BULK', 'Licence Ouverte 2.0',
    'https://www.etalab.gouv.fr/licence-ouverte-open-licence/',
    'OPEN_LICENSE', true, true, true, true, 'VERIFIED', 'INCREMENTAL_ARCHIVE',
    'Archive globale DILA et mises à jour officielles du fonds LEGI.'
) ON CONFLICT (source_key) DO NOTHING;
COMMIT;
