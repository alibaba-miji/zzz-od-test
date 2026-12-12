"""游戏控制器负责手柄转向，前台位移交给当前平台的鼠标驱动。"""

import sys
from unittest.mock import Mock

import pytest

from zzz_od.controller.zzz_pc_controller import PcControllerBase, ZPcController


@pytest.mark.parametrize('background_mode', [False, True])
def test_game_controller_dispatches_relative_motion(monkeypatch, background_mode):
    controller = object.__new__(ZPcController)
    controller.background_mode = background_mode
    mouse = Mock()
    monkeypatch.setattr(PcControllerBase, 'move_mouse_relative', mouse)
    pad = Mock()
    monkeypatch.setattr(controller, '_gamepad_turn', pad)

    controller.move_mouse_relative(0, 0)
    pad.assert_not_called()
    mouse.assert_not_called()
    controller.move_mouse_relative(18.4, -11.7)
    if background_mode:
        pad.assert_called_once_with(18.4, -11.7)
        mouse.assert_not_called()
    else:
        mouse.assert_called_once_with(18.4, -11.7)
        pad.assert_not_called()


@pytest.mark.skipif(sys.platform != 'win32', reason='Win32 Raw Input')
def test_windows_mouse_preserves_raw_relative_offsets(monkeypatch):
    from one_dragon.base.controller import pc_controller_base as windows

    native = object.__new__(windows.PcControllerBase)
    mode = Mock()
    device = Mock()
    monkeypatch.setattr(native, '_ensure_mouse_mode', mode)
    monkeypatch.setattr(windows, 'ctypes', device)
    native.move_mouse_relative(18.4, -11.7)
    mode.assert_called_once_with()
    device.windll.user32.mouse_event.assert_called_once_with(0x0001, 18, -11, 0, 0)
