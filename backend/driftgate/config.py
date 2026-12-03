from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+asyncpg://driftgate:driftgate@localhost:5432/driftgate"
    database_url_sync: str = "postgresql://driftgate:driftgate@localhost:5432/driftgate"

    secret_key: str = "dev-fernet-secret-key"
    downstream_default_secret: str = "dev-downstream-signing-secret-change-me"

    public_base_url: str = "http://localhost"
    demo_mode: bool = True
    workspace_ttl_hours: int = 24

    llm_provider: str = "anthropic"
    llm_api_key: str = ""
    llm_model_author: str = "claude-sonnet-4-20250514"
    llm_model_fast: str = "claude-haiku-4-5-20251001"
    llm_model_fallback: str = ""
    llm_budget_usd_daily: float = 10.0
    llm_budget_usd_per_workspace: float = 0.50
    llm_max_case_input_tokens: int = 40_000
    llm_max_case_output_tokens: int = 6_000

    github_token: str = ""
    github_repo: str = ""
    docs_allowlist: str = "localhost,127.0.0.1,vendor-sim"
    vendor_sim_url: str = "http://vendor-sim:8001"
    consumer_demo_url: str = "http://consumer-demo:8002"
    driftgate_ingest_base: str = "http://127.0.0.1:8000"

    ingress_max_body_bytes: int = 1_048_576  # 1 MB cap
    ingress_max_json_depth: int = 64
    signature_tolerance_seconds: int = 300  # +-5 minutes

    pipeline_batch_size: int = 50
    drain_rate_per_sec: int = 50
    sentinel_min_events: int = 3
    sentinel_window_seconds: int = 300
    sentinel_debounce_ms: int = 2500
    heal_cases_per_hour: int = 10


settings = Settings()
