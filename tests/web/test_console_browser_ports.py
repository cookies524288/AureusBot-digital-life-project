"""新壳合成服务保留实际监听套接字，避开 Chromium 禁止的随机端口。"""

import errno
import socket
from typing import cast

import httpx
import pytest

from tests.web import test_console_browser as console


def test_browser_listener_keeps_bound_port_until_its_context_closes() -> None:
    with socket.socket() as first:
        console._bind_browser_listener(first)
        first.listen()
        first_address = first.getsockname()
        assert first_address[0] == "127.0.0.1"
        assert first_address[1] in console._BROWSER_PORTS
        assert first.fileno() >= 0
        with socket.socket() as second:
            console._bind_browser_listener(second)
            second.listen()
            assert second.getsockname()[1] in console._BROWSER_PORTS
            assert second.getsockname() != first_address
            assert first.getsockname() == first_address
        assert second.fileno() == -1
        assert first.fileno() >= 0
    assert first.fileno() == -1


@pytest.mark.parametrize("error_code", [errno.EACCES, errno.EADDRNOTAVAIL])
def test_browser_listener_does_not_hide_non_occupancy_errors(error_code: int) -> None:
    failure = OSError(error_code, "合成非占用错误")
    attempts = []

    class FailedListener:
        def bind(self, address: tuple[str, int]) -> None:
            attempts.append(address)
            raise failure

    with pytest.raises(OSError) as caught:
        console._bind_browser_listener(cast(socket.socket, FailedListener()))
    assert caught.value is failure
    assert len(attempts) == 1


def test_browser_listener_reports_when_all_allowed_ports_are_occupied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ports = [20_000, 20_001]
    monkeypatch.setattr(console, "_BROWSER_PORTS", ports)
    attempts = []

    class OccupiedListener:
        def bind(self, address: tuple[str, int]) -> None:
            attempts.append(address[1])
            raise OSError(errno.EADDRINUSE, "合成端口已占用")

    with pytest.raises(OSError, match="范围已全部占用") as caught:
        console._bind_browser_listener(cast(socket.socket, OccupiedListener()))
    assert caught.value.errno == errno.EADDRINUSE
    assert attempts == ports


def test_launcher_receipt_uses_the_bound_browser_port() -> None:
    with console._receipt_server() as (port, checked, _exited):
        assert port in console._BROWSER_PORTS
        with httpx.Client(trust_env=False) as client:
            response = client.get(f"http://127.0.0.1:{port}/{console.RECEIPT_TOKEN}")
        assert response.status_code == 200
        assert response.text == "running" and checked.is_set()
