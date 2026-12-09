from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.8-flash"
    # Temporary compatibility: the existing Render service stores a Gemini
    # API key under OPENAI_API_KEY. Remove this alias after migration.
    openai_api_key: str | None = None
    github_token: str | None = None
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174,https://codemedic-repo.vercel.app"
    max_repository_files: int = 100
    max_file_bytes: int = 100_000
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def origins(self) -> list[str]:
        configured = [item.strip() for item in self.cors_origins.split(",") if item.strip()]
        local_origins = [
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:5174",
    "http://localhost:5174",
    "https://codemedic-repo.vercel.app",
]
        return list(dict.fromkeys([*configured, *local_origins]))

@lru_cache
def get_settings() -> Settings:
    return Settings()
