"""在临时用户目录验证原生每日定时，不向真实 launchd 或游戏提交任务。"""

import importlib.util
import plistlib
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from zzz_od.macos import enter


@pytest.fixture
def schedule(monkeypatch):
    script = Path(enter.__file__).resolve().parents[3] / 'tools/macos/schedule.py'
    spec = importlib.util.spec_from_file_location('mac_schedule', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.subprocess, 'run', Mock())
    return module


def test_install_daily_calendar_and_uninstall(schedule, tmp_path):
    run = schedule.subprocess.run
    domain = 'gui/501'
    plist = tmp_path / 'Library' / 'LaunchAgents' / f'{schedule.LABEL}.plist'
    run.return_value.returncode = 113  # 首次查询，服务未加载
    schedule.configure('install', tmp_path, domain)
    run.assert_called_with(['/bin/launchctl', 'bootstrap', domain, str(plist)], check=True)
    contents = plistlib.loads(plist.read_bytes())
    assert contents['StartCalendarInterval'] == {'Hour': 6, 'Minute': 0}
    assert 'RunAtLoad' not in contents
    assert contents['LimitLoadToSessionType'] == 'Aqua'
    args = contents['ProgramArguments']
    assert args[:4] == ['/usr/bin/curl', '--disable', '--noproxy', '*']
    assert args[args.index('--request') + 1] == 'POST'
    assert args[-1] == 'http://127.0.0.1:23001/game/run/one-dragon?block=false'
    assert Path(contents['StandardOutPath']).parent.is_dir()

    run.reset_mock()
    run.return_value.returncode = 0
    schedule.configure('install', tmp_path, domain)
    run.assert_called_once_with(['/bin/launchctl', 'print', f'{domain}/{schedule.LABEL}'],
                                capture_output=True)
    schedule.configure('uninstall', tmp_path, domain)
    run.assert_called_with(['/bin/launchctl', 'bootout', f'{domain}/{schedule.LABEL}'], check=True)
    assert not plist.exists()
    run.return_value.returncode = 113
    schedule.configure('uninstall', tmp_path, domain)


def test_install_preserves_edited_schedule(schedule, tmp_path):
    plist = tmp_path / 'Library' / 'LaunchAgents' / f'{schedule.LABEL}.plist'
    plist.parent.mkdir(parents=True)
    data = plistlib.dumps({'Label': schedule.LABEL, 'StartInterval': 90})
    plist.write_bytes(data)
    with pytest.raises(ValueError, match='已有不同配置'):
        schedule.configure('install', tmp_path, 'gui/501')
    assert plist.read_bytes() == data


def test_bootstrap_failure_can_be_retried(schedule, tmp_path):
    run = schedule.subprocess.run
    absent = subprocess.CompletedProcess([], 113)
    run.side_effect = [absent, subprocess.CalledProcessError(5, 'bootstrap')]
    with pytest.raises(subprocess.CalledProcessError):
        schedule.configure('install', tmp_path, 'gui/501')
    run.side_effect = [absent, subprocess.CompletedProcess([], 0)]
    schedule.configure('install', tmp_path, 'gui/501')
    assert run.call_args.args[0][1] == 'bootstrap'
