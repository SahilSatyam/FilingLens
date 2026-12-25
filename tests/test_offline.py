"""Network guard and fixture round trip. [R46]"""

from __future__ import annotations

import socket

import pytest

from filinglens.eval.offline import NetworkBlocked, block_network


def test_blocks_non_loopback_connect_and_dns() -> None:
    with block_network() as attempts:
        s = socket.socket()
        with pytest.raises(NetworkBlocked):
            s.connect(("93.184.216.34", 80))
        s.close()
        with pytest.raises(NetworkBlocked):
            socket.getaddrinfo("example.com", 80)
        assert "93.184.216.34" in attempts and "example.com" in attempts


def test_loopback_is_allowed_and_guard_is_removed_after() -> None:
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    port = srv.getsockname()[1]
    with block_network():
        c = socket.socket()
        c.connect(("127.0.0.1", port))  # allowed
        c.close()
    c2 = socket.socket()
    c2.connect(("127.0.0.1", port))
    c2.close()
    srv.close()
    # guard is gone: getaddrinfo to a non-local name no longer raises NetworkBlocked
    try:
        socket.getaddrinfo("example.invalid", 80)
    except socket.gaierror:
        pass


def test_all_of_127_slash_8_counts_as_loopback() -> None:
    from filinglens.eval.offline import _is_local

    assert _is_local("127.0.0.2") and _is_local("::1") and _is_local("localhost")
    assert not _is_local("10.0.0.5") and not _is_local("api.deepseek.com")


def test_tier_a_refuses_remote_endpoints() -> None:
    from filinglens.eval.offline import assert_local_endpoints

    assert_local_endpoints(
        "postgresql://u:p@127.0.0.2:5432/db", "file:./mlruns", "http://localhost:5000"
    )
    with pytest.raises(NetworkBlocked):
        assert_local_endpoints("postgresql://u:p@db.example.com:5432/db")
    with pytest.raises(NetworkBlocked):
        assert_local_endpoints("http://0.0.0.0:5000")
