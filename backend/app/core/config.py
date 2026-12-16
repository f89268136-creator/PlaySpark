from decimal import Decimal
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://playspark:local-development@127.0.0.1/playspark"
    app_origin: str = "http://app.localhost:8080"
    runtime_origin: str = "http://games.localhost:8080"
    preview_secret: SecretStr = SecretStr("development-local-preview-key")
    oss_region: str = ""
    oss_endpoint: str = ""
    oss_bucket: str = ""
    oss_access_key_id: SecretStr = SecretStr("")
    oss_access_key_secret: SecretStr = SecretStr("")
    oss_security_token: SecretStr = SecretStr("")
    model_base_url: str = ""
    model_name: str = ""
    model_api_key: SecretStr = SecretStr("")
    model_wire_api: Literal["chat_completions", "responses"] = "chat_completions"
    model_development_stream: bool = False
    creator_daily_job_limit: int = Field(default=10, gt=0)
    creator_storage_limit_bytes: int = Field(default=256 * 1024 * 1024, gt=0)
    model_input_price_per_million: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=8)
    model_output_price_per_million: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=8)
    model_price_currency: str = Field(default="CNY", pattern=r"^[A-Z]{3}$")
    inspection_browser_executable: str = ""
    github_oauth_client_id: str = ""
    github_oauth_client_secret: SecretStr = SecretStr("")
    smtp_host: str = ""
    smtp_port: int = Field(default=465, ge=1, le=65535)
    smtp_from: str = ""
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_use_ssl: bool = True

    @field_validator("model_input_price_per_million", "model_output_price_per_million", mode="before")
    @classmethod
    def optional_price(cls, value):
        return None if value == "" else value
