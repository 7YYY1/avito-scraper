from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    bot_token: str
    db_path: str = "avito.db"
    check_interval: int = 300
    allowed_users: str = ""

    def get_allowed_users(self) -> list[int]:
        if not self.allowed_users.strip():
            return []
        return [int(uid.strip()) for uid in self.allowed_users.split(",") if uid.strip()]


settings = Settings()
