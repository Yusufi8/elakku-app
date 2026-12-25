"""Elakku.

Settings use ELAKKU_* names. The older JOBPILOT_* names (from when Elakku was called JobPilot) still work, so
existing .env files and server settings keep running; when both are set, the ELAKKU_* value wins."""
import os


def alias_env() -> None:
    for key, value in list(os.environ.items()):
        if key.startswith("JOBPILOT_"):
            os.environ.setdefault("ELAKKU_" + key[len("JOBPILOT_"):], value)


alias_env()
