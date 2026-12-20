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


class JobSettings(BaseSettings):
    """定期実行の保存先と監視閾値。Composeでは /app/data 配下を使う。"""

    model_config = ENV_SETTINGS

    backup_dir: Path = Path("data/backup")
    backup_verify_db: str | None = None
    job_log_dir: Path = Path("data/logs")
    job_lock_dir: Path = Path("data/locks")
    # 空き容量の下限。機体の容量は環境ごとに違うため既定値は置かない。
    monitor_min_free_mb: int | None = Field(default=None, ge=1)
    # 日別Open APIは10分ごとなので、その2周期を更新停止の目安にする。
    monitor_stall_minutes: int = Field(default=20, ge=1)
    monitor_fail_streak: int = Field(default=3, ge=1)
