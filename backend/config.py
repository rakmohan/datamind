"""
Central configuration for DataMind.
All settings overridable via environment variables or .env file.
"""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── LLM ──────────────────────────────────────────────────────────────────
    # Options: "anthropic" | "openai"
    llm_provider: str = Field(default="anthropic")
    llm_model: str = Field(default="claude-sonnet-4-6")
    anthropic_api_key: str = Field(default="")
    openai_api_key: str = Field(default="")
    llm_temperature: float = Field(default=0.0)
    llm_max_tokens: int = Field(default=2048)

    # ── Embeddings ────────────────────────────────────────────────────────────
    # Options: "fastembed" | "openai"
    embedding_provider: str = Field(default="fastembed")
    embedding_model: str = Field(default="BAAI/bge-small-en-v1.5")
    openai_embedding_model: str = Field(default="text-embedding-3-small")

    # ── Qdrant ───────────────────────────────────────────────────────────────
    qdrant_host: str = Field(default="localhost")
    qdrant_port: int = Field(default=6333)
    qdrant_collection: str = Field(default="datamind_definitions")

    # ── Catalog Store (PostgreSQL) ────────────────────────────────────────────
    catalog_postgres_dsn: str = Field(
        default="postgresql+asyncpg://datamind:datamind@localhost:5432/datamind"
    )

    # ── BigQuery Connector ────────────────────────────────────────────────────
    bq_project_id: str = Field(default="")
    bq_credentials_file: str = Field(default="")   # path to service account JSON
    bq_location: str = Field(default="US")

    # ── PostgreSQL Connector (target DB to scan — not the catalog store) ──────
    pg_connector_dsn: str = Field(default="")       # e.g. postgresql://user:pass@host:5432/db
    pg_connector_id: str = Field(default="postgres")

    # ── Retrieval ─────────────────────────────────────────────────────────────
    top_k: int = Field(default=5)
    rrf_k: int = Field(default=60)

    # ── Classification ────────────────────────────────────────────────────────
    sample_size: int = Field(default=100)           # rows sampled per field for semantic type inference
    classification_confidence_threshold: float = Field(default=0.8)  # below this → HitL review
    field_mappings_path: str = Field(default="config/field_mappings.yaml")

    # ── Agent ─────────────────────────────────────────────────────────────────
    max_agent_iterations: int = Field(default=10)

    # ── Quality ───────────────────────────────────────────────────────────────
    quality_completeness_weight: float = Field(default=0.4)
    quality_uniqueness_weight: float = Field(default=0.3)
    quality_freshness_weight: float = Field(default=0.3)
    quality_alert_threshold: float = Field(default=0.8)   # score below this triggers alert

    # ── LangSmith (optional) ──────────────────────────────────────────────────
    langsmith_api_key: str = Field(default="")
    langsmith_project: str = Field(default="datamind")
    langsmith_tracing: bool = Field(default=False)

    # ── API ───────────────────────────────────────────────────────────────────
    api_host: str = Field(default="0.0.0.0")
    api_port: int = Field(default=8010)
    api_cors_origins: list[str] = Field(default=["*"])
    log_level: str = Field(default="INFO")

    # ── MCP ───────────────────────────────────────────────────────────────────
    mcp_port: int = Field(default=8011)


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
