"""SCP transfer logic, kept separate from the GUI."""

import os
import posixpath
import shlex
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode

import paramiko
from scp import SCPClient

PLEX_LOCAL_URL = "http://localhost:32400"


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


def _plex_get(client: paramiko.SSHClient, path: str, token: str, params: dict | None = None) -> str:
    """GET a Plex API path via curl on the Pi, so Plex only needs to listen on localhost."""
    query = urlencode({**(params or {}), "X-Plex-Token": token})
    command = f"curl -sSf {shlex.quote(f'{PLEX_LOCAL_URL}{path}?{query}')}"
    _, stdout, stderr = client.exec_command(command, timeout=30)
    output = stdout.read().decode(errors="replace")
    if stdout.channel.recv_exit_status() != 0:
        raise RuntimeError(stderr.read().decode(errors="replace").strip() or "curl failed")
    return output


def scan_plex_library(client: paramiko.SSHClient, token: str, dest: str) -> str:
    """Ask Plex to scan dest, returning the name of what is being scanned.

    Scans just dest within the library that contains it, or every library if none does.
    """
    dest = posixpath.normpath(dest)
    sections = ET.fromstring(_plex_get(client, "/library/sections", token))
    for section in sections.iter("Directory"):
        for location in section.iter("Location"):
            root = posixpath.normpath(location.get("path", ""))
            if dest == root or dest.startswith(root + "/"):
                _plex_get(
                    client, f"/library/sections/{section.get('key')}/refresh", token, {"path": dest}
                )
                return section.get("title", "library")
    _plex_get(client, "/library/sections/all/refresh", token)
    return "all libraries"
