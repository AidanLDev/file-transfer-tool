"""SCP transfer logic, kept separate from the GUI."""

import os
from pathlib import Path
from typing import Callable

import paramiko
from scp import SCPClient


class AuthenticationRequired(Exception):
    """Key/agent auth failed; the caller should ask the user for a password."""


def total_size(paths: list[str]) -> int:
    total = 0
    for p in paths:
        path = Path(p)
        if path.is_dir():
            total += sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
        else:
            total += path.stat().st_size
    return total


def connect(host: str, port: int, user: str, password: str | None = None) -> paramiko.SSHClient:
    client = paramiko.SSHClient()
    client.load_system_host_keys()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(
            host,
            port=port,
            username=user,
            password=password,
            look_for_keys=password is None,
            allow_agent=password is None,
            timeout=10,
        )
    except paramiko.AuthenticationException:
        client.close()
        if password is None:
            raise AuthenticationRequired()
        raise
    return client


def transfer(
    client: paramiko.SSHClient,
    paths: list[str],
    dest: str,
    progress: Callable[[int, str], None],
) -> None:
    """Copy each path to dest, reporting (cumulative_bytes_sent, current_filename)."""
    sent_per_file: dict[str, int] = {}

    def on_progress(filename, size, sent):
        if isinstance(filename, bytes):
            filename = filename.decode(errors="replace")
        sent_per_file[filename] = sent
        progress(sum(sent_per_file.values()), os.path.basename(filename))

    with SCPClient(client.get_transport(), progress=on_progress) as scp:
        for p in paths:
            scp.put(p, remote_path=dest, recursive=os.path.isdir(p))
