import re
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

CURRENT_PATH = Path(__file__).resolve().parent
PROJECT_PATH = CURRENT_PATH.parents[1]

DEFAULT_INITIAL_EXTENSIONS = (
    "yt_dl_bot.cogs.maincog",
    "yt_dl_bot.cogs.systemcog",
)


class Settings(BaseSettings):
    INITIAL_EXTENSIONS: tuple[str, ...] = DEFAULT_INITIAL_EXTENSIONS

    DISCORD_KEY: SecretStr

    LOG_CHANNEL: int
    VIDEO_OUTPUT_CHANNEL: int
    DOWNLOAD_CHANNEL: int
    SHORT_LINK_HOSTS: tuple[str, ...] = ()

    SAVE_PATH: Path = Path("downloads")
    TMP_PATH: Path = Path("downloads/cache")
    LOG_PATH: Path = Path("logs")

    @field_validator("SHORT_LINK_HOSTS")
    @classmethod
    def normalize_short_link_hosts(cls, hosts: tuple[str, ...]) -> tuple[str, ...]:
        normalized = tuple(host.strip().lower().removesuffix(".") for host in hosts)
        label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
        tld = r"[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?"
        if any(
            len(host) > 253 or not re.fullmatch(rf"(?:{label}\.)+{tld}", host)
            for host in normalized
        ):
            raise ValueError("SHORT_LINK_HOSTS must contain DNS hostnames without URLs or ports")
        return normalized

    model_config = SettingsConfigDict(
        env_file=(
            f"{PROJECT_PATH}/.env",
            f"{CURRENT_PATH}/.env",
            f"{CURRENT_PATH}/.env.local",
            f"{CURRENT_PATH}/.env.develop",
            f"{CURRENT_PATH}/.env.production",
        ),
        env_file_encoding="utf-8",
        extra="ignore",
    )
