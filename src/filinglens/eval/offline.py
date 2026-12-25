"""Network guard for Tier A: only loopback connections are allowed. [R45, R46]

Python-level sockets are blocked (httpx, openai, huggingface_hub, urllib). Postgres talks
through libpq on loopback, which the guard does not touch and does not need to.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

_AF_UNIX = getattr(socket, "AF_UNIX", None)  # absent on Windows
_LOCAL = {"127.0.0.1", "::1", "localhost", ""}


def _is_local(host: str) -> bool:
    if host in _LOCAL or host.startswith("/"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback  # all of 127.0.0.0/8 and ::1
    except ValueError:
        return False


def assert_local_endpoints(*urls: str) -> None:
    """libpq and subprocesses bypass the socket patch, so Tier A also refuses non-loopback
    database or tracking URLs up front (review finding M3)."""
    from urllib.parse import urlsplit

    for url in urls:
        if not url or url.startswith("file:"):
            continue
        host = urlsplit(url).hostname or ""
        if not _is_local(host):
            raise NetworkBlocked(f"Tier A needs loopback endpoints; got host {host!r}")


class NetworkBlocked(RuntimeError):
    """A Tier A run tried to reach a non-loopback address."""


def _host(address: Any) -> str:
    if isinstance(address, tuple) and address:
        return str(address[0])
    return str(address)  # unix socket path


@contextmanager
def block_network() -> Iterator[list[str]]:
    """Raise NetworkBlocked on any connect or DNS lookup to a non-loopback host.

    Yields the list of blocked attempts, so a caller can see them even if code swallowed the error.
    """
    attempts: list[str] = []
    orig_connect, orig_ex = socket.socket.connect, socket.socket.connect_ex
    orig_gai = socket.getaddrinfo

    def check(host: str) -> None:
        if not _is_local(host):
            attempts.append(host)
            raise NetworkBlocked(f"network call blocked in Tier A: {host}")

    def connect(self: socket.socket, address: Any) -> None:
        if self.family != _AF_UNIX:
            check(_host(address))
        return orig_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> int:
        if self.family != _AF_UNIX:
            check(_host(address))
        return orig_ex(self, address)

    def getaddrinfo(host: Any, *a: Any, **k: Any) -> Any:
        check(str(host) if host is not None else "")
        return orig_gai(host, *a, **k)

    socket.socket.connect = connect  # type: ignore[method-assign,assignment]
    socket.socket.connect_ex = connect_ex  # type: ignore[method-assign,assignment]
    socket.getaddrinfo = getaddrinfo
    try:
        yield attempts
    finally:
        socket.socket.connect = orig_connect  # type: ignore[method-assign]
        socket.socket.connect_ex = orig_ex  # type: ignore[method-assign]
        socket.getaddrinfo = orig_gai
