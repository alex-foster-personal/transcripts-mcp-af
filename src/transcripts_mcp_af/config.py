"""Settings from a TOML file. See config.example.toml."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")
KEYS = frozenset({"archive_dir", "host", "port", "allowed_hosts"})


class ConfigError(Exception):
    """A missing or invalid setting: the server refuses to start."""


@dataclass(frozen=True)
class Config:
    archive_dir: Path
    host: str
    port: int
    allowed_hosts: tuple[str, ...]


def load(path: Path) -> Config:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read config file {path}: {exc}") from exc
    unknown = sorted(set(data) - KEYS)
    if unknown:
        raise ConfigError(f"unknown setting(s) in {path}: {', '.join(unknown)}")

    raw_dir = data.get("archive_dir")
    if not isinstance(raw_dir, str) or not raw_dir:
        raise ConfigError(f"set archive_dir in {path} to the folder that holds your transcripts")
    archive_dir = Path(raw_dir).expanduser()
    if not archive_dir.is_absolute():
        archive_dir = path.parent / archive_dir
    if not archive_dir.is_dir():
        raise ConfigError(f"archive_dir {archive_dir} is not a folder")

    host = data.get("host", "127.0.0.1")
    if host not in LOOPBACK_HOSTS:
        raise ConfigError(f"host {host!r} is not loopback; use one of {', '.join(LOOPBACK_HOSTS)}")
    port = data.get("port", 8814)
    if type(port) is not int or not 0 < port < 65536:
        raise ConfigError(f"port {port!r} is not a port number")
    hosts = data.get("allowed_hosts", [f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"])
    if not isinstance(hosts, list) or not all(isinstance(item, str) and item for item in hosts):
        raise ConfigError("allowed_hosts must be a list of strings")
    return Config(archive_dir.resolve(), host, port, tuple(hosts))
