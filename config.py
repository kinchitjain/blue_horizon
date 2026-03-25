from pydantic_settings import BaseSettings
from pydantic import field_validator
from functools import lru_cache
from typing import Optional


class Settings(BaseSettings):
    # App
    app_name: str = "Blue Horizon AI Concierge"
    app_version: str = "1.0.0"
    debug: bool = False

    # ─── Neon PostgreSQL ───────────────────────────────────────────────────────
    # e.g. postgresql+asyncpg://user:pass@ep-xxx.neon.tech/dbname?sslmode=require
    database_url: str

    # ─── Redis Cloud ───────────────────────────────────────────────────────────
    # Full rediss:// URL (note: rediss = TLS). Redis Cloud provides this in the
    # dashboard under "Connect > redis-cli > Public endpoint".
    # Format: rediss://default:<PASSWORD>@<HOST>:<PORT>
    redis_url: str = "rediss://default:password@redis-xxxxx.c1.us-east-1-2.ec2.redns.redis-cloud.com:12345"

    # Optional: explicit password separate from URL (takes precedence if set)
    redis_password: Optional[str] = None

    # Connection pool tuning for Redis Cloud (higher latency than local)
    redis_max_connections: int = 50
    redis_socket_timeout: float = 5.0          # seconds before a command times out
    redis_socket_connect_timeout: float = 3.0  # seconds to establish connection
    redis_retry_on_timeout: bool = True
    redis_retry_attempts: int = 3              # max retries per failed command
    redis_retry_delay: float = 0.1            # initial backoff in seconds (doubles each attempt)
    redis_health_check_interval: int = 30     # ping idle connections every N seconds

    # TTLs
    redis_ttl_seconds: int = 300         # default cache TTL (5 min)
    redis_session_ttl: int = 3600        # chat session TTL (1 hour)
    redis_nlp_ttl: int = 120             # NLP query cache (2 min)
    redis_vector_ttl: int = 600          # vector search cache (10 min)
    redis_availability_ttl: int = 300    # room availability cache (5 min)

    # Circuit breaker — relaxed thresholds to avoid false trips on remote Redis
    redis_circuit_breaker_threshold: int = 10      # failures before opening (was 5)
    redis_circuit_breaker_timeout: float = 60.0    # seconds before probing (was 30)

    # ─── Anthropic (all AI: concierge, text-to-SQL, LlamaIndex LLM) ──────────────
    anthropic_api_key: str

    # ─── OpenAI — no longer used, kept optional so existing .env files don't break ─
    openai_api_key: Optional[str] = None

    # ─── LlamaIndex / Vector Store ─────────────────────────────────────────────
    vector_index_persist_dir: str = "./vector_store"

    @field_validator("redis_url")
    @classmethod
    def validate_redis_url(cls, v: str) -> str:
        # Accept both redis:// and rediss:// — use rediss:// only if your
        # Redis instance explicitly supports TLS (check your provider dashboard)
        return v

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"  # silently ignore any extra env vars (e.g. old OPENAI_API_KEY)


@lru_cache()
def get_settings() -> Settings:
    return Settings()
