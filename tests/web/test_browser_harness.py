"""Chromium startup diagnostics with synthetic process, clock and DevTools responses."""

import errno
import subprocess
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import pytest

from tests.web import browser_harness as harness
from tests.web import test_console_browser as console


@pytest.mark.parametrize("code", [0, 17])
def test_console_reports_early_exit_of_the_launched_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    process = Mock(spec=subprocess.Popen)
    process.poll.return_value = code
    monkeypatch.setattr(console, "_chrome", lambda: "synthetic-executable")
    monkeypatch.setattr(console.subprocess, "Popen", Mock(return_value=process))
    monkeypatch.setattr(harness, "sleep", Mock(side_effect=AssertionError("unexpected wait")))
    with (
        pytest.raises(AssertionError, match=f"exited with code {code}") as caught,
        console._console_browser(tmp_path, "synthetic-origin", 1280, 800),
    ):
        pytest.fail("An exited process cannot provide a debugging socket")
    assert str(tmp_path) not in str(caught.value)
    assert "synthetic" not in str(caught.value)
    process.wait.assert_called_once_with(timeout=10)


@pytest.mark.parametrize("state", ["missing", "locked", "empty"])
def test_running_browser_has_one_port_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    process = Mock(spec=subprocess.Popen)
    process.poll.return_value = None
    port = tmp_path / "DevToolsActivePort"
    denied = PermissionError(errno.EACCES, "synthetic lock", str(port))
    if state != "missing":
        port.touch()
    if state == "locked":
        monkeypatch.setattr(Path, "read_text", Mock(side_effect=denied))
    monkeypatch.setattr(harness, "monotonic", Mock(side_effect=[0.0, 9.99, 10.0]))
    pause = Mock()
    monkeypatch.setattr(harness, "sleep", pause)
    if state == "locked":
        with pytest.raises(PermissionError) as failure:
            harness._debug_socket(tmp_path, process)
        assert failure.value is denied
        diagnostic = denied.__notes__[0]
    else:
        with pytest.raises(AssertionError) as timeout:
            harness._debug_socket(tmp_path, process)
        diagnostic = str(timeout.value)
    assert "still running" in diagnostic and "10 seconds" in diagnostic
    assert str(tmp_path) not in diagnostic
    pause.assert_called_once_with(pytest.approx(0.01))


def test_ready_port_after_exclusive_write_uses_one_local_lookup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    process = Mock(spec=subprocess.Popen)
    process.poll.return_value = None
    port = tmp_path / "DevToolsActivePort"
    port.touch()
    denied = PermissionError(errno.EACCES, "synthetic lock", str(port))
    monkeypatch.setattr(Path, "read_text", Mock(side_effect=[denied, "", "9381\n/unused"]))
    pause = Mock()
    monkeypatch.setattr(harness, "sleep", pause)
    connection = Mock()
    connection.getresponse.return_value = BytesIO(b'[{"type":"page","webSocketDebuggerUrl":"tab"}]')
    connect = Mock(return_value=connection)
    monkeypatch.setattr(harness, "HTTPConnection", connect)
    assert harness._debug_socket(tmp_path, process) == "tab"
    assert [call.args[0] for call in pause.call_args_list] == [0.02, 0.05]
    connect.assert_called_once_with("127.0.0.1", 9381, timeout=5)
    connection.request.assert_called_once_with("GET", "/json/list")
    connection.close.assert_called_once_with()


@pytest.mark.parametrize("value", ["synthetic-private-value", "0", "65536", "-1", "1_2"])
def test_malformed_port_fails_without_disclosing_contents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    process = Mock(spec=subprocess.Popen)
    process.poll.return_value = None
    (tmp_path / "DevToolsActivePort").write_text(f"{value}\n/unused", encoding="utf-8")
    monkeypatch.setattr(harness, "sleep", Mock(side_effect=AssertionError("unexpected wait")))
    monkeypatch.setattr(
        harness, "HTTPConnection", Mock(side_effect=AssertionError("unexpected HTTP"))
    )
    with pytest.raises(ValueError, match="invalid debug port") as caught:
        harness._debug_socket(tmp_path, process)
    assert value not in str(caught.value)


def test_unrelated_permission_failure_propagates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    process = Mock(spec=subprocess.Popen)
    process.poll.return_value = None
    (tmp_path / "DevToolsActivePort").touch()
    denied = PermissionError(errno.EACCES, "unrelated", str(tmp_path / "other"))
    monkeypatch.setattr(Path, "read_text", Mock(side_effect=denied))
    monkeypatch.setattr(harness, "sleep", Mock(side_effect=AssertionError("unexpected wait")))
    with pytest.raises(PermissionError) as caught:
        harness._debug_socket(tmp_path, process)
    assert caught.value is denied
