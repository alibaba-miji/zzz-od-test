"""前台输入、有效帧重试及焦点丢失时的按键收尾。"""

import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, PropertyMock, call

import numpy as np
import pytest

from one_dragon.base.controller.controller_base import ControllerBase
from one_dragon.base.geometry.point import Point
from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.operation.operation import Operation
from one_dragon.base.operation.operation_node import OperationNode
from one_dragon.base.operation.operation_round_result import OperationRoundResultEnum

if sys.platform != 'darwin':
    pytest.skip('需要 macOS 云客户端适配', allow_module_level=True)

from zzz_od.macos import controller as mac
from zzz_od.macos.controller import MacButtons, MacController, _CloudKeyboard
from zzz_od.macos.window import Viewport


def test_repeated_world_shortcut_clicks_visible_entry(viewport):
    ctrl = object.__new__(MacController)
    ctrl._last_shortcut = None
    ctrl.btn_controller = MagicMock()
    ctrl.btn_controller.require_view.return_value = viewport
    ctrl._mouse_down = Mock(return_value=nullcontext())
    p = Point(80, 45)
    assert ctrl.click(p, pc_alt=True, gamepad_key='map')
    assert ctrl.click(p, pc_alt=True, gamepad_key='map')
    ctrl._mouse_down.assert_called_once_with(viewport, viewport.point(p))


@pytest.mark.parametrize(
    'text_center,card_center',
    [
        (Point(1820, 881), (1600, 790)),  # 录像店角标
        (Point(1431, 516), (1600, 510)),  # 澄辉坪卡面的同名招牌
        (Point(1842, 606), (1600, 510)),  # 澄辉坪角标
    ],
)
def test_map_region_click_uses_card_body(text_center, card_center):
    controller = Mock()
    label = SimpleNamespace(center=text_center)
    grid = Rect(0, 90, 1920, 930)
    MacController.click_map_region(controller, label, grid)
    controller.click.assert_called_once()
    assert controller.click.call_args.args[0].tuple() == card_center


@pytest.mark.parametrize(
    'end_editor, expected', [('same', True), ('changed', False), (None, False)]
)
def test_native_editor_commits_once(monkeypatch, viewport, end_editor, expected):
    from pynput import keyboard

    editor = object() if end_editor else None
    key = object.__new__(_CloudKeyboard)
    key.require_view = Mock(return_value=viewport)
    focus = [editor, editor if end_editor == 'same' else object()]
    monkeypatch.setattr(
        'zzz_od.macos.controller.cloud_text_editor', lambda _: focus.pop(0)
    )
    write, tap = Mock(), Mock()
    monkeypatch.setattr(keyboard.Controller, 'type', write)
    monkeypatch.setattr(key, 'tap', tap)
    key.type('ABC')
    assert [c.args[0] for c in write.call_args_list] == list('ABC')
    assert tap.call_count == int(expected)


def test_transient_window_loss_waits_for_fresh_frame(monkeypatch):
    ctrl = object.__new__(MacController)
    ctrl.game_win, ctrl.btn_controller = Mock(), Mock()
    ctrl.game_win.is_win_valid = True
    image = np.ones((1080, 1920, 3), dtype=np.uint8)
    ctrl.game_win.capture.side_effect = (None, image)
    monkeypatch.setattr('zzz_od.macos.controller.time.sleep', lambda _: None)
    assert ctrl.get_screenshot() is image
    ctrl.btn_controller.reset.assert_called_once()
    assert not image[:24, 1680:].any()


def test_game_node_retries_missing_frame_then_receives_new_frame(monkeypatch):
    controller = object.__new__(MacController)
    image = np.ones((2, 2, 3), dtype=np.uint8)
    controller.screenshot = Mock(side_effect=[(1.0, None), (2.0, image)])
    op = Operation(SimpleNamespace(controller=controller))
    op.last_screenshot = np.zeros_like(image)
    handle = Mock(return_value=op.round_success())
    op._current_node = OperationNode('打开快捷手册', handle)
    monkeypatch.setattr(op, '_after_round_wait', lambda **_: None)

    missing = op._execute_one_round()
    assert missing.result == OperationRoundResultEnum.RETRY
    assert missing.status == '未取得有效的游戏画面'
    assert op.last_screenshot is None
    handle.assert_not_called()
    assert op._execute_one_round().is_success
    assert op.last_screenshot is image
    handle.assert_called_once_with(op)


def test_missing_frame_policy_is_scoped_to_one_operation_thread(monkeypatch):
    controller = object.__new__(MacController)
    ControllerBase.__init__(controller)
    frame = np.ones((2, 3, 3), dtype=np.uint8)
    capture = Mock(side_effect=[frame, None, None, None])
    controller.game_win = SimpleNamespace(capture=capture, is_win_valid=False)
    controller.btn_controller = Mock()
    op = Operation(SimpleNamespace(controller=controller))
    monkeypatch.setattr(op, '_after_round_wait', lambda **_: None)

    def read_in_both_threads(current):
        with ThreadPoolExecutor(max_workers=1) as worker:
            _, preview = worker.submit(controller.screenshot).result(timeout=5)
        assert preview is None
        controller.screenshot()
        return current.round_success()

    op._current_node = OperationNode('截图预览与任务同时运行', read_in_both_threads)
    result = op._execute_one_round()
    assert result.result == OperationRoundResultEnum.RETRY
    assert result.status == '未取得有效的游戏画面'
    # 同一线程已经退出任务轮次，独立预览恢复可选截图契约。
    assert controller.screenshot()[1] is None
    assert capture.call_count == 4


@pytest.mark.parametrize('controller_class,need_window,auto_capture', [
    (MacController, False, True),   # 入场节点自行处理无画面和窗口激活
    (MacController, True, False),   # 无截图的节点仍可执行
])
def test_nodes_with_their_own_capture_policy(controller_class, need_window, auto_capture):
    controller = object.__new__(controller_class)
    controller.screenshot = Mock(return_value=(1.0, None))
    op = Operation(SimpleNamespace(controller=controller), need_check_game_win=need_window)
    handle = Mock(return_value=op.round_success())
    op._current_node = OperationNode('检查', handle, screenshot_before_round=auto_capture)

    assert op._execute_one_round().is_success
    handle.assert_called_once_with(op)
    assert controller.screenshot.call_count == int(auto_capture)


@pytest.mark.parametrize(
    ('action', 'key'),
    [
        ('menu', 'esc'),
        ('map', 'n'),
        ('map_3d', 'm'),
        ('minimap', 'tab'),
        ('compendium', 'f2'),
        ('function_menu', '`'),
    ],
)
def test_locked_cursor_uses_game_shortcut(viewport, action, key):
    ctrl = object.__new__(MacController)
    ctrl._last_shortcut = None
    ctrl.btn_controller = MagicMock()
    ctrl.btn_controller.require_view.return_value = viewport
    assert ctrl.click(Point(20, 30), pc_alt=True, gamepad_key=action)
    ctrl.btn_controller.press.assert_called_once_with(key, 0.1)
    assert not ctrl.click(Point(-1, 30), pc_alt=True, gamepad_key=action)
    ctrl.btn_controller.mouse.press.assert_not_called()


@pytest.mark.parametrize('pc_alt', [False, True])
def test_missed_event_area_click_retries_without_mouse_down(monkeypatch, viewport, pc_alt):
    controller = object.__new__(MacController)
    buttons = MagicMock()
    controller.btn_controller = buttons
    buttons.require_view.return_value = viewport
    # 云客户端仍锁定光标，系统没有把指针移动到请求的事件区域。
    cursor = PropertyMock(return_value=viewport.point(Point(10, 10)))
    monkeypatch.setattr(type(buttons.mouse), 'position', cursor, raising=False)
    monkeypatch.setattr(mac.time, 'sleep', lambda _: None)
    area = SimpleNamespace(center=Point(80, 45), pc_alt=pc_alt, gamepad_key=None)
    loader = SimpleNamespace(get_area=Mock(return_value=area))
    op = Operation(SimpleNamespace(controller=controller, screen_loader=loader))

    def click_event(current):
        return current.round_by_click_area('零号空洞-事件', '空白')

    op._current_node = OperationNode('画面识别', click_event, screenshot_before_round=False)
    result = op._execute_one_round()

    assert result.result == OperationRoundResultEnum.RETRY
    assert result.status == '点击失败 空白'
    loader.get_area.assert_called_once_with('零号空洞-事件', '空白')
    cursor.assert_any_call(viewport.point(area.center))
    assert buttons.press.call_args_list == ([call('alt', None)] if pc_alt else [])
    assert buttons.release.call_args_list == ([call('alt')] if pc_alt else [])


def test_resize_between_move_and_press_sends_no_mouse_down(viewport):
    ctrl = object.__new__(MacController)
    ctrl.btn_controller = MagicMock()
    ctrl.btn_controller.require_view.side_effect = [viewport, None]
    assert ctrl.click(Point(12, 15)) is False
    ctrl.btn_controller.press.assert_not_called()


@pytest.mark.parametrize('device_error', [RuntimeError, OSError])
def test_mouse_device_error_propagates_and_releases_alt(monkeypatch, viewport, device_error):
    ctrl = object.__new__(MacController)
    ctrl.btn_controller = MagicMock()
    ctrl.btn_controller.require_view.return_value = viewport
    cursor = PropertyMock(side_effect=device_error('模拟设备故障'))
    monkeypatch.setattr(type(ctrl.btn_controller.mouse), 'position', cursor, raising=False)
    monkeypatch.setattr(mac.time, 'sleep', lambda _: None)

    with pytest.raises(device_error, match='模拟设备故障'):
        ctrl.click(Point(10, 10), pc_alt=True)

    ctrl.btn_controller.press.assert_called_once_with('alt', None)
    ctrl.btn_controller.release.assert_called_once_with('alt')


def test_drag_releases_on_exception(viewport):
    ctrl = object.__new__(MacController)
    ctrl.btn_controller = MagicMock()
    ctrl.btn_controller.require_view.return_value = viewport
    with pytest.raises(InterruptedError), ctrl._mouse_down(viewport, (155, 85)):
        raise InterruptedError
    ctrl.btn_controller.press.assert_called_once_with('mouse_left', None)
    ctrl.btn_controller.release.assert_called_once_with('mouse_left')


def test_direct_mouse_press_outside_game_keeps_cursor(viewport):
    buttons = object.__new__(MacButtons)
    buttons.require_view = lambda: viewport
    buttons.mouse = MagicMock()
    buttons.mouse.position = (2, 3)
    with pytest.raises(RuntimeError):
        buttons.press('mouse_left')
    assert buttons.mouse.position == (2, 3)
    buttons.mouse.press.assert_not_called()


def test_relative_motion_does_not_run_into_window_edge(monkeypatch):
    view = Viewport(9, Rect(0, 0, 160, 90), Rect(0, 0, 160, 90), 160, 90)
    ctrl = object.__new__(mac.MacController)
    ctrl.standard_width, ctrl.standard_height = 160, 90
    ctrl.btn_controller = Mock()
    ctrl.btn_controller.require_view.return_value = view
    post = Mock()
    monkeypatch.setattr(mac.cg, 'CGEventPost', post)
    monkeypatch.setattr(mac.time, 'sleep', lambda _: None)
    ctrl.move_mouse_relative(113, -41)
    events = [call.args[1] for call in post.call_args_list]
    assert len(events) == 4
    for field, expected in [
        (mac.cg.kCGMouseEventDeltaX, 113),
        (mac.cg.kCGMouseEventDeltaY, -41),
    ]:
        parts = [mac.cg.CGEventGetIntegerValueField(e, field) for e in events]
        assert sum(parts) == expected
        assert max(map(abs, parts)) <= 30
    assert all(tuple(mac.cg.CGEventGetLocation(e)) == (80, 45) for e in events)
    ctrl.btn_controller.require_view.side_effect = [view, None]
    post.reset_mock()
    with pytest.raises(RuntimeError):
        ctrl.move_mouse_relative(80, 0)
    assert post.call_count == 1


@pytest.mark.parametrize('down', [3, -2, 0])
def test_wheel_keeps_direction_and_notches(monkeypatch, down):
    view = Viewport(12, Rect(1, 4, 161, 94), Rect(1, 4, 161, 94), 160, 90)
    ctrl = object.__new__(mac.MacController)
    ctrl.btn_controller = Mock()
    ctrl.btn_controller.require_view.return_value = view
    post = Mock()
    monkeypatch.setattr(mac.cg, 'CGEventPost', post)
    monkeypatch.setattr(mac.time, 'sleep', lambda _: None)
    ctrl.scroll(down, Point(86, 41))
    events = [call.args[1] for call in post.call_args_list]
    assert len(events) == abs(down)
    assert (
        sum(
            mac.cg.CGEventGetIntegerValueField(e, mac.cg.kCGScrollWheelEventDeltaAxis1)
            for e in events
        )
        == down
    )
    assert all(tuple(mac.cg.CGEventGetLocation(e)) == (87, 45) for e in events)
