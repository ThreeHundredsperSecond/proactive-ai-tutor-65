from pathlib import Path
from typing import Literal

from pydantic import HttpUrl, PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_title: str = "Тьютор по профильной математике ЕГЭ"
    database_url: SecretStr | None = None
    jwt_secret: SecretStr | None = None
    jwt_ttl_minutes: PositiveInt = 60

    llm_provider: Literal["local", "yandex"] = "local"
    llm_version: str | None = None
    qwen_base_url: HttpUrl = HttpUrl("http://127.0.0.1:18094/v1/")
    qwen_model: str = ""
    qwen_timeout_seconds: PositiveInt = 60
    yandex_folder_id: str | None = None
    yandex_model: str | None = None
    yandex_api_key: SecretStr | None = None

    retrieval_enabled: bool = False
    e5_model: str = "intfloat/multilingual-e5-small"
    e5_revision: str = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
    e5_index_path: Path | None = None
