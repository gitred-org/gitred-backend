from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    forgejo_url: str = Field(
        default="http://localhost:3000/api/v1",
        validation_alias=AliasChoices("FORGEJO_URL", "URL_FORGEJO"),
    )
    client_id: str = ""
    client_secret: str = ""
    redirect_uri: str = "http://localhost:8000/auth/callback"
    frontend_url: str = "http://localhost:4200"
    cookie_key: str = ""
    cookie_secure: bool = False
    cookie_samesite: str = "lax"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_file_depth=3,
        extra="ignore",
        populate_by_name=True,
    )


settings = Settings()
