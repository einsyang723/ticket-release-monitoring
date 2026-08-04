"""設定管理:以 pydantic-settings 讀取 .env 與環境變數。"""

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """全域設定,所有設定值一律經由此類別讀取。"""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    discord_bot_token: str = ""
    line_channel_secret: str = ""
    line_channel_access_token: str = ""
    database_path: str = "./data/notifier.db"
    poll_interval_seconds: int = 60
    notify_cooldown_seconds: int = 300
    webhook_port: int = 8000
    public_base_url: str = ""
    # 瀏覽器匯出的 Netscape 格式 cookies.txt 路徑(選配);
    # tixCraft 部分頁面需要登入 session 才能存取,留空則不帶 cookies
    tixcraft_cookies_file: str = ""

    @field_validator("poll_interval_seconds")
    @classmethod
    def _check_poll_interval(cls, v: int) -> int:
        """輪詢頻率下限保護:不得低於 30 秒。"""
        if v < 30:
            raise ValueError("POLL_INTERVAL_SECONDS 不得低於 30")
        return v


@lru_cache
def get_settings() -> Settings:
    """取得快取的全域設定實例。"""
    return Settings()
