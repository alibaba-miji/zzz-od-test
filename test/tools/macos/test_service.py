"""命令行服务管理的进程所有权与失败收尾，套接字和子进程均使用替身。"""

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from zzz_od.macos import enter

pytestmark = pytest.mark.skipif(
    sys.platform != 'darwin', reason='服务进程管理使用 macOS 文件锁'
)


@pytest.fixture
def service(tmp_path):
    script = Path(enter.__file__).resolve().parents[3] / 'tools/macos/service.py'
    spec = importlib.util.spec_from_file_location('mac_service', script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.PID_FILE = tmp_path / 'server.json'
    mod.LOG = tmp_path / 'server.log'
    return mod


def test_duplicate_start_keeps_managed_process(service):
    service.managed_process = lambda: object()
    service.ready = lambda: True
    service.subprocess = Mock()
    service.start()
    service.subprocess.Popen.assert_not_called()


def test_stop_ignores_reused_pid(service):
    service.PID_FILE.write_text(json.dumps({'pid': 7, 'created': 123.0}))
    process = Mock()
    process.create_time.return_value = 456.0
    service.psutil = SimpleNamespace(Process=lambda _: process)
    service.stop()
    process.terminate.assert_not_called()


def test_pid_write_failure_reaps_own_child(service, tmp_path):
    service.PID_FILE = tmp_path / 'missing' / 'server.json'
    service.socket = MagicMock()
    service.psutil = MagicMock()
    service.psutil.Process.return_value.create_time.return_value = 123.0
    service.subprocess = MagicMock()
    child = service.subprocess.Popen.return_value
    child.pid = 7
    child.poll.return_value = None
    with pytest.raises(OSError):
        service.start()
    child.terminate.assert_called_once()
    child.wait.assert_called_once()
