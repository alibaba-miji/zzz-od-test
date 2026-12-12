"""桌面进程的权限与启动检查。使用只读查询替身，无需创建窗口或系统事件监听。"""

import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytestmark = pytest.mark.skipif(sys.platform != 'darwin', reason='macOS 桌面适配')


@pytest.fixture
def desktop():
    pytest.importorskip('PySide6.QtWidgets')
    pytest.importorskip('qfluentwidgets')
    from zzz_od.macos import desktop

    return desktop


@pytest.mark.parametrize('missing', ['辅助功能', '输入监控'])
def test_hotkeys_start_once_after_permission_refresh(desktop, monkeypatch, missing):
    ctx = object.__new__(desktop.MacDesktopContext)
    ctx.ready_for_application = True
    ctx._btn_listener_started = ctx._btn_listener_closed = False
    ctx.btn_listener = Mock()
    states = {'辅助功能': True, '屏幕录制': False, '模拟输入': False, '输入监控': True}
    states[missing] = False
    monkeypatch.setattr(desktop, 'read_permissions', lambda: states)

    ctx._start_btn_listener()
    ctx.btn_listener.start.assert_not_called()

    states[missing] = True
    assert ctx.enable_authorized_listener(states)
    assert ctx.enable_authorized_listener(states)
    ctx.btn_listener.start.assert_called_once_with()


def test_refresh_updates_permission_text_settings_link_and_key_recording(desktop, monkeypatch):
    card = Mock()
    states = {'辅助功能': True, '屏幕录制': True, '模拟输入': True, '输入监控': False}
    monkeypatch.setattr(desktop, 'read_permissions', lambda: states)
    opener = Mock()
    monkeypatch.setattr(desktop.QDesktopServices, 'openUrl', opener)

    card.ctx.enable_authorized_listener.return_value = False
    desktop.DesktopPermissionCard.refresh(card)
    card.key_recording_available.emit.assert_called_with(False)
    card.privacy_button.setVisible.assert_called_with(True)
    assert '输入监控未授权' in card.setContent.call_args.args[0]
    opener.assert_not_called()
    desktop.DesktopPermissionCard._open_privacy(card)
    assert opener.call_args.args[0].toString().endswith('?Privacy_ListenEvent')

    states['输入监控'] = True
    card.ctx.enable_authorized_listener.return_value = True
    desktop.DesktopPermissionCard.refresh(card)
    card.key_recording_available.emit.assert_called_with(True)
    card.privacy_button.setVisible.assert_called_with(False)
    assert '输入监控已授权' in card.setContent.call_args.args[0]


@pytest.mark.parametrize('installed,game_path', [(True, ''), (False, '旧游戏路径')])
def test_preflight_checks_registered_cloud_bundle(desktop, monkeypatch, installed, game_path):
    from one_dragon.utils import yolo_config_utils
    from zzz_od.gui.dialog.pre_flight_check_dialog import check_pre_flight
    from zzz_od.macos import window

    monkeypatch.setattr(window, 'cloud_client_url', lambda: object() if installed else None)
    monkeypatch.setattr(yolo_config_utils, 'is_model_existed', lambda *_: True)
    ctx = SimpleNamespace(
        game_account_config=SimpleNamespace(game_path=game_path),
        model_config=SimpleNamespace(flash_classifier='test'),
    )
    issues = check_pre_flight(ctx)
    assert [name for name, _, _ in issues] == ([] if installed else ['未找到已安装的云·绝区零客户端'])


def test_script_settings_use_mac_controls_and_permission_gated_recording(desktop, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from one_dragon.base.config.yaml_config import YamlConfig
    from one_dragon.envs.env_config import EnvConfig
    from one_dragon_qt.widgets.setting_card import key_setting_card
    from zzz_od.gui.view.setting.app_setting_interface import AppSettingInterface

    app = QApplication.instance() or QApplication([])
    ctx = object.__new__(desktop.MacDesktopContext)
    ctx.ready_for_application = False
    ctx.env_config = object.__new__(EnvConfig)
    YamlConfig.__init__(ctx.env_config, 'env', is_mock=True)
    ctx.repo_config = Mock()
    ctx.repo_config.get_source_options.return_value = []
    ctx.repo_config.get_source_default.return_value = ''
    ctx.env_config.repo_config = ctx.repo_config
    ctx.env_config.developer_mode = True
    states = {'辅助功能': True, '屏幕录制': True, '模拟输入': True, '输入监控': False}
    monkeypatch.setattr(desktop, 'read_permissions', lambda: states)
    listener = Mock()
    monkeypatch.setattr(key_setting_card, 'PcButtonListener', listener)

    pages = AppSettingInterface(ctx)
    page = pages.findChild(desktop.MacSettingEnvInterface, 'setting_env_interface')
    pages.pivot.widget(page.objectName()).click()
    assert pages.stacked_widget.currentWidget() is page
    app.processEvents()
    app.processEvents()
    assert page.screenshot_method_opt.isHidden()
    assert not page.pip_source_opt.isVisibleTo(page)
    assert not page.pip_choose_best_btn.isVisibleTo(page)
    assert page.proxy_type_opt.isVisibleTo(page)
    assert page.proxy_type_opt.isEnabled() and page.copy_screenshot_opt.isEnabled()
    assert page.developer_mode_opt.isEnabled() and not page.debug_opt.isHidden()
    page.key_debug_input.btn.click()
    assert not page.key_group.isEnabled()
    listener.assert_not_called()

    states['输入监控'] = True
    page.on_interface_shown()
    assert page.key_group.isEnabled()
    page.key_debug_input.btn.click()
    listener.return_value.start.assert_called_once()
    old_key = ctx.env_config.key_debug
    page.key_debug_input._on_key_press('f6')
    assert ctx.env_config.key_debug == 'f6'
    listener.return_value.stop.assert_called_once()
    assert ctx.env_config.file_path is None
    page.key_debug_input._on_key_signal(old_key)

    calls = []
    monkeypatch.setattr(ctx, 'init', lambda: calls.append(ctx.env_config.is_debug))
    initial = ctx.env_config.is_debug
    page.debug_opt.btn.setChecked(not initial)
    assert not calls
    app.processEvents()
    page.debug_opt.btn.setChecked(initial)
    app.processEvents()
    assert calls == [not initial, initial]
    assert ctx.env_config.is_debug == initial
    pages.close()


def test_async_reinit_from_worker_runs_on_qt_main_thread(desktop):
    from threading import Thread, current_thread, main_thread

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    ctx = object.__new__(desktop.MacDesktopContext)
    threads = []
    ctx.init = lambda: threads.append(current_thread())
    worker = Thread(target=ctx.init_async)
    worker.start()
    worker.join()
    assert not threads
    app.processEvents()
    assert threads == [main_thread()]


def test_mac_game_settings_keep_keyboard_bindings_and_permissions(desktop, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from one_dragon.base.config.yaml_config import YamlConfig
    from zzz_od.config.game_config import GameConfig, GameKeyAction
    from zzz_od.gui.view.setting.app_setting_interface import AppSettingInterface

    app = QApplication.instance() or QApplication([])
    ctx = object.__new__(desktop.MacDesktopContext)
    ctx.ready_for_application = False
    ctx.game_config = object.__new__(GameConfig)
    YamlConfig.__init__(ctx.game_config, 'game', is_mock=True)
    states = {'辅助功能': True, '屏幕录制': True, '模拟输入': True, '输入监控': False}
    monkeypatch.setattr(desktop, 'read_permissions', lambda: states)

    pages = AppSettingInterface(ctx)
    page = pages.findChild(desktop.MacSettingGameInterface, 'setting_game_interface')
    page.on_interface_shown()
    app.processEvents()
    assert set(page._key_cards) == set(GameKeyAction)
    for action, card in page._key_cards.items():
        assert card.adapter.field == f'key_{action.value.value}'
        assert card.adapter.config is ctx.game_config
    assert '输入监控未授权' in page.permissions.contentLabel.text()
    assert not page._keyboard_group.isEnabled()
    assert not hasattr(page, 'background_mode_switch')
    states['输入监控'] = True
    page.on_interface_shown()
    assert page._keyboard_group.isEnabled()
    pages.close()


@pytest.mark.parametrize('failure', [FileNotFoundError('script missing'), subprocess.TimeoutExpired('onedragon', 105)])
def test_mcp_runner_reports_launcher_error(desktop, monkeypatch, failure):
    from zzz_od.gui.view.devtools import mcp_service_interface as page
    from zzz_od.macos import mcp_service

    command = Mock(side_effect=failure)
    monkeypatch.setattr(mcp_service.subprocess, 'run', command)
    monkeypatch.setattr(page, '_query_run_status', lambda port: 'idle')
    runner = page.McpServiceRunner('start', page.DEFAULT_MCP_PORT)
    messages = []
    runner.finished.connect(lambda message, status: messages.append((message, status)))
    runner.run()
    assert len(messages) == 1
    assert 'start 失败' in messages[0][0] and messages[0][1] == 'idle'


def test_mcp_restart_stops_on_failed_stop(desktop, monkeypatch):
    from zzz_od.macos import mcp_service

    command = Mock(return_value=subprocess.CompletedProcess([], 1, '任务仍在运行'))
    monkeypatch.setattr(mcp_service.subprocess, 'run', command)
    assert mcp_service.control_server('restart', 23001) == '任务仍在运行'
    command.assert_called_once()
    assert command.call_args.args[0][-1] == 'stop'


def test_mcp_gui_probes_cli_endpoint_and_tails_cli_log(desktop, monkeypatch):
    import runpy
    from pathlib import Path

    from zzz_od.backend.entry import server
    from zzz_od.gui.view.devtools import mcp_service_interface as page
    from zzz_od.macos import mcp_service

    project = Path(server.__file__).resolve().parents[4]
    monkeypatch.setattr(page, '_project_root', lambda: project)
    cli = runpy.run_path(str(project / 'tools/macos/service.py'))
    assert cli['HOST'] == server.DEFAULT_HOST
    assert cli['PORT'] == server.DEFAULT_PORT == page.DEFAULT_MCP_PORT
    assert page._health_url(page.DEFAULT_MCP_PORT) == cli['BASE'] + '/health'
    assert page._server_log_path() == cli['LOG']
    command = Mock()
    monkeypatch.setattr(mcp_service.subprocess, 'run', command)
    result = mcp_service.control_server('start', page.DEFAULT_MCP_PORT + 1)
    assert str(cli['PORT']) in result
    command.assert_not_called()
