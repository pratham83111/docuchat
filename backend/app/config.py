from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = ""
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    # comma-separated models tried in order when the main one is unavailable
    llm_fallback_models: str = "openai/gpt-oss-20b"
    judge_model: str = "qwen/qwen3.8-27b"
    allowed_origins: str = "http://localhost:3000"
    max_upload_mb: int = 10
    max_pdf_pages: int = 100
    embed_model: str = "BAAI/bge-small-en-v1.5"
    chunk_chars: int = 3200
    chunk_overlap: int = 400
    top_k: int = 5
    auth_jwks_url: str = "http://localhost:3000/api/auth/jwks"
    auth_issuer: str = "http://localhost:3000"
    auth_audience: str = "http://localhost:3000"
    # quotas per user id; days are UTC
    guest_max_documents: int = 3
    guest_daily_questions: int = 20
    user_max_documents: int = 20
    user_daily_questions: int = 100
    # saved chat history per user id
    guest_max_conversations: int = 10
    user_max_conversations: int = 100
    max_conversation_messages: int = 40
    # S3-compatible storage for original PDFs; empty means disabled
    storage_endpoint: str = ""
    storage_region: str = ""
    storage_bucket: str = ""
    storage_access_key_id: str = ""
    storage_secret_access_key: str = ""
    # background ingestion worker
    worker_enabled: bool = True
    worker_poll_seconds: float = 2.0


settings = Settings()
