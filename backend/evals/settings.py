"""Evaluations take explicit process settings only, never local .env credentials."""

from pydantic_settings import SettingsConfigDict

from app.core.config import Settings as AppSettings


class Settings(AppSettings):
    model_config = SettingsConfigDict(env_file=None)
