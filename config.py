"""Loads Pi connection settings from the .env file, with real env vars taking priority."""

import os
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parent / ".env"


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip("'\"")
    return values


class Settings:
    def __init__(self, env_path: Path = ENV_PATH):
        file_values = _read_env_file(env_path)

        def get(key: str, default: str = "") -> str:
            return os.environ.get(key) or file_values.get(key, default)

        self.pi_user = get("PI_USER")
        self.pi_host = get("PI_HOST")
        self.pi_port = int(get("PI_PORT", "22"))
        self.default_dest = get("PI_DEFAULT_DEST", "/home")
        self.default_source = get("LOCAL_DEFAULT_SOURCE", "/mnt/hdd/Media")
        self.plex_token = get("PLEX_TOKEN")

    @property
    def is_configured(self) -> bool:
        return bool(self.pi_user and self.pi_host)

    @property
    def ssh_target(self) -> str:
        return f"{self.pi_user}@{self.pi_host}"
