from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env", override=False)


class Settings(BaseSettings):
    app_env: str = "development"
    app_secret_key: str = "local-only-change-this-secret"
    database_url: str = "sqlite:///./twiggy.db"
    aws_bearer_token_bedrock: str = ""
    aws_region: str = "us-east-2"
    aws_location_web_api_key: str = ""
    aws_location_routes_api_key: str = ""
    bedrock_model_id: str = "global.amazon.nova-2-lite-v1:0"
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_transcription_model: str = "whisper-large-v3-turbo"
    llm_input_usd_per_1m: float | None = None
    llm_output_usd_per_1m: float | None = None
    frontend_origins: str = "http://localhost:5173"
    mcp_resource_url: str = "http://localhost:8000/mcp"
    mcp_issuer_url: str = "http://localhost:8000/auth"
    mcp_allowed_hosts: str = "localhost:*,127.0.0.1:*,[::1]:*"
    mcp_allowed_origins: str = "http://localhost:5173"
    eval_token_enabled: bool = True
    demo_accounts_enabled: bool = True
    weather_api_url: str = "https://api.open-meteo.com/v1/forecast"
    dataset_dir: str = "1797832421911-twiggy_genie_v1/twiggy_genie_v1"
    token_expiry_minutes: int = 60 * 24 * 7

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.frontend_origins.split(",") if origin.strip()]

    @property
    def mcp_hosts(self) -> list[str]:
        return [host.strip() for host in self.mcp_allowed_hosts.split(",") if host.strip()]

    @property
    def mcp_origins(self) -> list[str]:
        return [origin.strip() for origin in self.mcp_allowed_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

