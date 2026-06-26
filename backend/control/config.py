"""Discord-Bot-Konfiguration. Reihenfolge: Env > settings.json (Block "discord") ;
Token zusätzlich aus secrets/discord_token.txt. Token NIE in git/settings.json."""
import os
from dataclasses import dataclass

from backend.settings import SECRETS_DIR, load_settings

_TOKEN_FILE = SECRETS_DIR / "discord_token.txt"


@dataclass
class DiscordConfig:
    token: str
    admin_channel_id: int
    admin_user_id: int
    guild_id: int


def _token_from_secret() -> str:
    return _TOKEN_FILE.read_text(encoding="utf-8").strip() if _TOKEN_FILE.exists() else ""


def _int(env_key: str, settings_block: dict, settings_key: str) -> int:
    val = os.getenv(env_key)
    if val is not None:
        return int(val)
    return int(settings_block.get(settings_key, 0))


def load_discord_config() -> DiscordConfig:
    block = load_settings().get("discord", {})
    token = os.getenv("DISCORD_TOKEN") or _token_from_secret()
    return DiscordConfig(
        token=token,
        admin_channel_id=_int("DISCORD_ADMIN_CHANNEL_ID", block, "admin_channel_id"),
        admin_user_id=_int("DISCORD_ADMIN_USER_ID", block, "admin_user_id"),
        guild_id=_int("DISCORD_GUILD_ID", block, "guild_id"),
    )
