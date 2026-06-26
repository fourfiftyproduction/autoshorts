from backend.control.config import load_discord_config


def test_env_takes_priority(monkeypatch):
    monkeypatch.setenv("DISCORD_TOKEN", "tok")
    monkeypatch.setenv("DISCORD_ADMIN_CHANNEL_ID", "123")
    monkeypatch.setenv("DISCORD_ADMIN_USER_ID", "456")
    monkeypatch.setenv("DISCORD_GUILD_ID", "789")
    c = load_discord_config()
    assert c.token == "tok"
    assert c.admin_channel_id == 123
    assert c.admin_user_id == 456
    assert c.guild_id == 789


def test_falls_back_to_settings(monkeypatch):
    for k in ("DISCORD_TOKEN", "DISCORD_ADMIN_CHANNEL_ID",
              "DISCORD_ADMIN_USER_ID", "DISCORD_GUILD_ID"):
        monkeypatch.delenv(k, raising=False)
    import backend.control.config as cfgmod
    monkeypatch.setattr(cfgmod, "_token_from_secret", lambda: "filetok")
    monkeypatch.setattr(cfgmod, "load_settings", lambda: {
        "discord": {"admin_channel_id": 11, "admin_user_id": 22, "guild_id": 33}})
    c = load_discord_config()
    assert c.token == "filetok"
    assert c.admin_channel_id == 11 and c.admin_user_id == 22 and c.guild_id == 33
