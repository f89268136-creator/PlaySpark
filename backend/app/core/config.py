from typing import Literal

from pydantic import SecretStr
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
    inspection_browser_executable: str = ""
