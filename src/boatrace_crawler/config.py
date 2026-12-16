from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_SETTINGS = SettingsConfigDict(
    env_file=".env", extra="ignore", hide_input_in_errors=True
)


class DatabaseSettings(BaseSettings):
    model_config = ENV_SETTINGS

    db_host: str = Field(default="shared-mysql", min_length=1)
    db_port: int = Field(default=3306, ge=1, le=65535)
    db_name: str = Field(default="boatrace", min_length=1)
    db_user: str = Field(default="boatrace_user", min_length=1)
    db_password: SecretStr | None = None


class RawSettings(BaseSettings):
    model_config = ENV_SETTINGS

    raw_data_dir: Path = Path("data/raw")
