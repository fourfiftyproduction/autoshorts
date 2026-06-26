"""Discord Control-Bot Entrypoint.
Aufruf (cwd autoshorts-v2):
  PYTHONPATH=. .venv/bin/python -m scripts.run_bot
"""
from backend.control.bot import run
from backend.control.config import load_discord_config

if __name__ == "__main__":
    run(load_discord_config())
