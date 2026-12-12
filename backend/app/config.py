from urllib.parse import urlparse
import re
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    debug: bool = False
    database_url: str = ""
    platform_admin_database_url: str = ""
    legal_corpus_ingest_database_url: str = ""
    oidc_issuer: str = ""
    oidc_audience: str = ""
    oidc_jwks_url: str = ""
    oidc_algorithms: str = "RS256"
    oidc_provider: str = "auth0"
    oidc_client_id: str = ""
    # Optional additional OIDC ID-token audience for the native Android client.
    # Kept separate from the server-side web authorization-code client.
    oidc_native_client_id: str = ""
    oidc_scopes: str = "openid profile email"
    oidc_server_sessions_enabled: bool = False
    oidc_session_encryption_key: str = ""
    oidc_redirect_uri: str = ""
    oidc_authorization_audience: str = ""
    oidc_identity_compat_issuer: str = ""
    oidc_identity_subject_prefix: str = "auth0|"
    oidc_email_claim: str = "email"
    oidc_email_verified_claim: str = "email_verified"
    cors_origins: str = ""
    invitation_base_url: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    document_storage_path: str = "/var/lib/cfdt-juris/documents"
    aws_endpoint_url_s3: str = ""
    aws_region: str = ""
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    document_storage_bucket: str = ""
    trusted_source_documents_enabled: bool = False
    cgfp_index_path: str = ""
    cgfp_enabled: bool = True
    vector_search_enabled: bool = True
    # Optional local-only ONNX cross-encoder. Disabled until model files and
    # available RAM/CPU have been validated on the target runtime.
    juris_short_citation_ids_enabled: bool = False
    juris_literal_ellipsis_repair_enabled: bool = False
    juris_generation_format_recovery_enabled: bool = False
    juris_rejection_audit_enabled: bool = False
    # Founder-only public relevance ablation; legal and privacy checks are unchanged.
    juris_public_relevance_trial_enabled: bool = False
    # FPT corpus review: ranking before topic rejection; legal/privacy gates unchanged.
    juris_corpus_review_enabled: bool = False
    juris_article_links_enabled: bool = False
    juris_legal_graph_enabled: bool = False
    juris_persistent_graph_enabled: bool = False
    juris_legal_playbooks_enabled: bool = False
    juris_semantic_routing_enabled: bool = False
    juris_phone_hybrid_verify_enabled: bool = False
    # Opt-in: full current-turn text only for the sole OIDC-bound founder.
    # Default chat uses the existing grounded hybrid pipeline; experiments are opt-in.
    juris_simple_pipeline_enabled: bool = True
    # Audit experiments: opt-in until a frozen before/after evaluation exists.
    juris_semantic_degrades_to_deterministic: bool = False
    juris_hybrid_with_semantic_plan: bool = False
    juris_structured_case_facts_enabled: bool = False
    # Isolate the later indemnity-specific research experiment from general safeguards.
    juris_indemnity_research_trial_enabled: bool = False
    juris_institutional_scope_observation_enabled: bool = False
    juris_structured_documentary_fallback_enabled: bool = False
    # Draft-only provenance ledger for new dossiers, no legal validation.
    juris_union_dossier_workspace_enabled: bool = False
    juris_structured_dossier_review_enabled: bool = False
    juris_instance_research_deadline_enabled: bool = False
    # Optional literal offsets in cited public stored documents only.
    juris_public_evidence_anchors_enabled: bool = False
    juris_mechanism_cards_enabled: bool = False
    juris_personal_phone_models_enabled: bool = False
    juris_personal_phone_user_id: str = ""
    legal_cross_encoder_enabled: bool = False
    legal_cross_encoder_onnx_path: str = ""
    legal_cross_encoder_tokenizer_path: str = ""
    legal_cross_encoder_top_k: int = 30
    legal_cross_encoder_max_length: int = 384
    legal_cross_encoder_threads: int = 1
    # Fiabilité identique pour tous : quand True, le cross-encoder local n'est plus réservé au fondateur.
    legal_cross_encoder_all_users: bool = False
    # Classement par cross-encoder dès la préparation des sources (un seul passage, scores réutilisés
    # ensuite pour l'ordre de génération). Sans effet si le cross-encoder est désactivé.
    juris_cross_encoder_early_enabled: bool = False
    # Protection contre les exclusions thématiques lexicales : seuls les N premiers candidats du
    # cross-encoder dont le score atteint ce seuil sont protégés. None = scores enregistrés, aucune
    # protection (le seuil dépend du modèle ONNX et doit être calibré sur la grille de recette).
    juris_cross_encoder_guard_min_score: float | None = None
    juris_cross_encoder_guard_top_n: int = 3
    # Section « analyse et réserves » (raisonnement ancré sur les propositions validées).
    juris_conversational_answer_enabled: bool = False
    juris_answer_completeness_enabled: bool = False
    juris_unified_coverage_enabled: bool = False
    juris_request_grounded_coverage_enabled: bool = False
    juris_reasoning_section_enabled: bool = False
    # Déduplication corpus/PISTE d'un même article, toutes versions temporelles conservées.
    juris_source_dedup_enabled: bool = False
    # Founder pilot: parallel public PISTE seeds and existing corpus retrieval.
    juris_targeted_piste_enabled: bool = False
    juris_corpus_crosscheck_enabled: bool = False
    juris_parallel_regulatory_prefetch_enabled: bool = False
    juris_evidence_continuity_enabled: bool = False
    juris_corpus_marginal_passage_enabled: bool = False
    juris_explicit_coverage_enabled: bool = False
    juris_local_batch_search_enabled: bool = False
    juris_neon_exact_priority_enabled: bool = False
    juris_groq_safe_compaction_enabled: bool = False
    juris_literal_passage_contract_enabled: bool = False
    juris_strict_citable_evidence_enabled: bool = False
    juris_family_hybrid_enabled: bool = False
    juris_linked_evidence_enabled: bool = False
    ai_api_base_url: str = ""
    ai_api_key: str = ""
    ai_model: str = ""
    # Enable only for providers whose chat-completions API supports JSON mode.
    ai_supports_json_mode: bool = False
    # Exact model names verified with the configured chat-completions endpoint.
    ai_legal_synthesis_json_schema_models: str = ""
    ai_fallback_models: str = "gemini-3.5-flash-lite"
    groq_public_benchmark_enabled: bool = False
    # Explicit pilot opt-in; ordinary anonymized chat, not private file transfer.
    juris_groq_standard_enabled: bool = False
    juris_groq_fictional_case_enabled: bool = False
    ai_public_capacity_failover_enabled: bool = False
    juris_provider_resilience_enabled: bool = False
    groq_api_key: str = ""
    ai_timeout_seconds: float = 35.0
    ai_local_document_review_enabled: bool = False
    ai_local_documents_in_chat_enabled: bool = False
    startup_external_diagnostics_enabled: bool = False
    chat_rate_limit_per_minute: int = 10
    legifrance_environment: str = "sandbox"
    # Accept both documented LEGIFRANCE_* names and the common PISTE_* aliases.
    # This prevents valid credentials configured under the provider name from
    # being silently treated as absent by the staging runtime.
    legifrance_client_id: str = Field(
        default="", validation_alias=AliasChoices("LEGIFRANCE_CLIENT_ID", "PISTE_CLIENT_ID")
    )
    legifrance_client_secret: str = Field(
        default="", validation_alias=AliasChoices("LEGIFRANCE_CLIENT_SECRET", "PISTE_CLIENT_SECRET")
    )
    legifrance_scope: str = "openid"
    legifrance_timeout_seconds: float = 30.0
    legifrance_code_name: str = "Code général de la fonction publique"
    legifrance_cetat_fulltext_enabled: bool = False
    document_max_size_mb: int = 20
    clamav_host: str = "clamav"
    clamav_port: int = 3310
    clamav_timeout_seconds: float = 8.0
    private_instance_mode: bool = False
    private_instance_max_users: int = 10
    beta_max_users: int = 1
    stripe_billing_enabled: bool = False
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_automatic_tax_enabled: bool = True
    billing_success_url: str = "http://localhost:8000/?billing=success"
    billing_cancel_url: str = "http://localhost:8000/?billing=cancel"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


def _valid_https_or_local(url: str, allow_http_local: bool) -> bool:
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.hostname:
        return True
    return bool(allow_http_local and parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "idp"})


def validate_runtime_configuration(config: Settings) -> None:
    """Fail early on unsafe or incomplete production configuration."""
    if config.app_env not in {"development", "test", "production"}:
        raise RuntimeError("APP_ENV doit être development, test ou production.")
    if config.app_env == "production" and config.debug:
        raise RuntimeError("DEBUG doit être strictement désactivé en production.")

    algorithms = [part.strip() for part in config.oidc_algorithms.split(",") if part.strip()]
    if not algorithms or any(alg not in {"RS256", "ES256"} for alg in algorithms):
        raise RuntimeError("OIDC_ALGORITHMS doit contenir uniquement RS256 et/ou ES256.")
    if config.oidc_provider != "auth0":
        raise RuntimeError("OIDC_PROVIDER doit être auth0. Keycloak n’est plus un fournisseur runtime pris en charge.")
    if config.oidc_server_sessions_enabled:
        if not config.oidc_client_id or not config.oidc_issuer:
            raise RuntimeError("Les sessions OIDC serveur exigent OIDC_CLIENT_ID et OIDC_ISSUER.")
        if not config.oidc_redirect_uri.startswith("https://"):
            raise RuntimeError("OIDC_REDIRECT_URI doit être une URL HTTPS.")
        from .auth_session_crypto import decode_encryption_key
        try:
            decode_encryption_key(config.oidc_session_encryption_key)
        except ValueError as exc:
            raise RuntimeError("OIDC_SESSION_ENCRYPTION_KEY doit représenter exactement 32 octets.") from exc
    scopes = [scope for scope in config.oidc_scopes.split() if scope]
    if not scopes or "openid" not in scopes:
        raise RuntimeError("OIDC_SCOPES doit inclure le scope openid.")
    if config.oidc_server_sessions_enabled and config.oidc_provider == "auth0" and "offline_access" not in scopes:
        raise RuntimeError("Les sessions Auth0 côté serveur exigent le scope offline_access.")
    if config.oidc_provider == "auth0" and config.app_env == "production":
        if not config.oidc_client_id or not config.oidc_authorization_audience:
            raise RuntimeError("Auth0 exige OIDC_CLIENT_ID et OIDC_AUTHORIZATION_AUDIENCE en production.")
        if config.oidc_authorization_audience != config.oidc_audience:
            raise RuntimeError("OIDC_AUTHORIZATION_AUDIENCE doit être identique à OIDC_AUDIENCE.")
        if not config.oidc_identity_compat_issuer or not config.oidc_identity_subject_prefix:
            raise RuntimeError("La migration Auth0 exige OIDC_IDENTITY_COMPAT_ISSUER et OIDC_IDENTITY_SUBJECT_PREFIX.")
        if config.oidc_identity_compat_issuer == config.oidc_issuer:
            raise RuntimeError("L'émetteur de compatibilité historique doit être distinct de l'émetteur Auth0.")
    if config.oidc_provider == "auth0" and not config.oidc_identity_subject_prefix:
        raise RuntimeError("OIDC_IDENTITY_SUBJECT_PREFIX ne peut pas être vide avec Auth0.")

    if config.oidc_identity_compat_issuer and not _valid_https_or_local(
        config.oidc_identity_compat_issuer, config.app_env != "production"
    ):
        raise RuntimeError("OIDC_IDENTITY_COMPAT_ISSUER doit être une URL HTTPS valide en production.")
    if not config.oidc_email_claim or not config.oidc_email_verified_claim:
        raise RuntimeError("Les noms des claims OIDC d'e-mail ne peuvent pas être vides.")
    oidc_values = (config.oidc_issuer, config.oidc_audience, config.oidc_jwks_url)
    if any(oidc_values) and not all(oidc_values):
        raise RuntimeError("Configuration OIDC incomplète : ISSUER, AUDIENCE et JWKS_URL sont requis ensemble.")

    if config.private_instance_mode and config.private_instance_max_users != 10:
        raise RuntimeError("PRIVATE_INSTANCE_MAX_USERS doit être égal à 10 pour l'instance privée CFDT JURIS.")
    if not 0 <= config.beta_max_users <= 1000:
        raise RuntimeError("BETA_MAX_USERS doit être compris entre 0 (désactivé) et 1000.")
    if config.private_instance_mode and (config.stripe_secret_key or config.stripe_webhook_secret):
        raise RuntimeError("Stripe doit être entièrement désactivé en mode instance privée.")
    if config.stripe_billing_enabled and not (config.stripe_secret_key and config.stripe_webhook_secret):
        raise RuntimeError("STRIPE_BILLING_ENABLED exige les deux secrets Stripe.")
    if bool(config.stripe_secret_key) != bool(config.stripe_webhook_secret):
        raise RuntimeError("STRIPE_SECRET_KEY et STRIPE_WEBHOOK_SECRET doivent être configurés ensemble.")
    if config.app_env == "production" and config.stripe_secret_key:
        if not config.stripe_automatic_tax_enabled:
            raise RuntimeError("STRIPE_AUTOMATIC_TAX_ENABLED doit être activé pour les tarifs TTC.")
        for billing_url in (config.billing_success_url, config.billing_cancel_url):
            if not _valid_https_or_local(billing_url, False):
                raise RuntimeError("Les URL de retour Stripe doivent utiliser HTTPS en production.")

    if config.app_env == "production":
        if not config.database_url:
            raise RuntimeError("DATABASE_URL est obligatoire en production.")
        if not all(oidc_values):
            raise RuntimeError("OIDC doit être entièrement configuré en production.")
        if not _valid_https_or_local(config.oidc_issuer, False) or not _valid_https_or_local(config.oidc_jwks_url, False):
            raise RuntimeError("ISSUER et JWKS_URL doivent utiliser HTTPS en production.")
        origins = [origin.strip() for origin in config.cors_origins.split(",") if origin.strip()]
        if not origins or "*" in origins:
            raise RuntimeError("CORS_ORIGINS doit lister explicitement les origines autorisées en production.")
        for origin in origins:
            parsed = urlparse(origin)
            if parsed.scheme != "https" or not parsed.hostname or parsed.path not in ("", "/"):
                raise RuntimeError("Chaque origine CORS de production doit être une origine HTTPS valide.")
        if not config.legal_corpus_ingest_database_url:
            raise RuntimeError("LEGAL_CORPUS_INGEST_DATABASE_URL est obligatoire en production pour les imports du corpus juridique.")
        ingest_db = urlparse(config.legal_corpus_ingest_database_url)
        app_db = urlparse(config.database_url)
        if ingest_db.scheme not in {"postgres", "postgresql"} or ingest_db.username != "cfdt_juris_ingest":
            raise RuntimeError("LEGAL_CORPUS_INGEST_DATABASE_URL doit utiliser le rôle PostgreSQL dédié cfdt_juris_ingest.")
        if config.legal_corpus_ingest_database_url == config.database_url or ingest_db.username == app_db.username:
            raise RuntimeError("Le compte d'ingestion doit être distinct du compte PostgreSQL runtime.")
        if not config.platform_admin_database_url:
            raise RuntimeError("PLATFORM_ADMIN_DATABASE_URL est obligatoire en production pour isoler les opérations administrateur.")
        platform_db = urlparse(config.platform_admin_database_url)
        if platform_db.scheme not in {"postgres", "postgresql"} or platform_db.username != "cfdt_juris_platform_admin":
            raise RuntimeError("PLATFORM_ADMIN_DATABASE_URL doit utiliser le rôle dédié cfdt_juris_platform_admin.")
        if config.platform_admin_database_url in {config.database_url, config.legal_corpus_ingest_database_url} or platform_db.username in {app_db.username, ingest_db.username}:
            raise RuntimeError("Le compte administrateur doit être distinct des comptes runtime et ingestion.")

        storage_values = (config.aws_endpoint_url_s3, config.aws_region, config.aws_access_key_id,
                          config.aws_secret_access_key, config.document_storage_bucket)
        if not all(storage_values):
            raise RuntimeError("Le stockage objet privé est obligatoire en production ; configurez le bucket Neon S3.")
        storage_url = urlparse(config.aws_endpoint_url_s3)
        if storage_url.scheme != "https" or not storage_url.hostname or storage_url.path not in ("", "/") or storage_url.query or storage_url.fragment:
            raise RuntimeError("AWS_ENDPOINT_URL_S3 doit être une origine HTTPS valide.")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}", config.document_storage_bucket):
            raise RuntimeError("DOCUMENT_STORAGE_BUCKET invalide.")
    else:
        storage_values = (config.aws_endpoint_url_s3, config.aws_region, config.aws_access_key_id,
                          config.aws_secret_access_key, config.document_storage_bucket)
        if any(storage_values) and not all(storage_values):
            raise RuntimeError("Configuration du stockage objet incomplète : endpoint, région, identifiants et bucket sont requis ensemble.")

    if config.legifrance_environment not in {"sandbox", "production"}:
        raise RuntimeError("LEGIFRANCE_ENVIRONMENT doit être sandbox ou production.")
    if bool(config.legifrance_client_id) != bool(config.legifrance_client_secret):
        raise RuntimeError("Configuration PISTE incomplète : CLIENT_ID et CLIENT_SECRET sont requis ensemble.")
    if not 2 <= config.legifrance_timeout_seconds <= 60:
        raise RuntimeError("LEGIFRANCE_TIMEOUT_SECONDS doit être compris entre 2 et 60.")

    ai_values = (config.ai_api_base_url, config.ai_api_key, config.ai_model)
    if any(ai_values) and not all(ai_values):
        raise RuntimeError("Configuration IA incomplète : AI_API_BASE_URL, AI_API_KEY et AI_MODEL sont requis ensemble.")
    if config.ai_api_base_url:
        ai_url = urlparse(config.ai_api_base_url)
        if not ai_url.hostname or ai_url.path.rstrip("/") not in ("", "/v1", "/v1beta/openai") or ai_url.query or ai_url.fragment:
            raise RuntimeError("AI_API_BASE_URL doit être une origine, /v1 ou /v1beta/openai sans paramètres.")
        if config.app_env == "production" and ai_url.scheme != "https":
            raise RuntimeError("AI_API_BASE_URL doit utiliser HTTPS en production.")
    if (config.groq_public_benchmark_enabled or config.juris_groq_standard_enabled) and not config.groq_api_key.strip():
        raise RuntimeError("GROQ_API_KEY requis lorsque Groq est explicitement activé.")
    if not 2 <= config.ai_timeout_seconds <= 120:
        raise RuntimeError("AI_TIMEOUT_SECONDS doit être compris entre 2 et 120.")
    if not 1 <= config.chat_rate_limit_per_minute <= 120:
        raise RuntimeError("CHAT_RATE_LIMIT_PER_MINUTE doit être compris entre 1 et 120.")
    if not 1 <= config.document_max_size_mb <= 100:
        raise RuntimeError("DOCUMENT_MAX_SIZE_MB doit être compris entre 1 et 100.")
    if not 1 <= config.clamav_port <= 65535 or not 1 <= config.clamav_timeout_seconds <= 60:
        raise RuntimeError("Configuration ClamAV invalide.")

    smtp_values = (config.smtp_host, config.smtp_from)
    if any(smtp_values) and not all(smtp_values):
        raise RuntimeError("Configuration SMTP incomplète : hôte et adresse expéditeur requis.")
    if not 1 <= config.smtp_port <= 65535:
        raise RuntimeError("SMTP_PORT invalide.")
    smtp_requested = bool(config.smtp_host or config.smtp_from)
    if smtp_requested:
        if not all((config.smtp_host, config.smtp_from, config.invitation_base_url)):
            raise RuntimeError("Invitations par e-mail : SMTP_HOST, SMTP_FROM et INVITATION_BASE_URL sont requis ensemble.")
        if not _valid_https_or_local(config.invitation_base_url, config.app_env != "production"):
            raise RuntimeError("INVITATION_BASE_URL doit utiliser HTTPS en production (HTTP localhost autorisé en développement).")


settings = Settings()
