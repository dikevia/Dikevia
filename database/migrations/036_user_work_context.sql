BEGIN;
-- Per-user work context within the active tenant. The collectivity FK is
-- composite, so a user cannot bind their profile to another tenant's local corpus.
CREATE TABLE user_work_context (
    organization_id uuid NOT NULL,
    user_id uuid NOT NULL,
    public_service text NOT NULL CHECK (public_service IN ('FPT','FPE','FPH')),
    employer_name text NOT NULL CHECK (char_length(btrim(employer_name)) BETWEEN 2 AND 180),
    collectivity_id uuid,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (organization_id, user_id),
    FOREIGN KEY (organization_id, user_id)
        REFERENCES memberships(organization_id, user_id) ON DELETE CASCADE,
    FOREIGN KEY (organization_id, collectivity_id)
        REFERENCES collectivities(organization_id, id) ON DELETE RESTRICT,
    CHECK (public_service = 'FPT' OR collectivity_id IS NULL)
);

ALTER TABLE user_work_context ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_work_context FORCE ROW LEVEL SECURITY;
CREATE POLICY user_work_context_tenant_owner_isolation ON user_work_context
    USING (
        organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid
        AND user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
    )
    WITH CHECK (
        organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid
        AND user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
    );
GRANT SELECT, INSERT, UPDATE, DELETE ON user_work_context TO cfdt_juris_app;
COMMIT;
