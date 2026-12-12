"""验证云流识别与单个已登录账号的运行前提。"""

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest
from PIL import Image

from one_dragon.base.config.one_dragon_config import InstanceRun

if sys.platform != 'darwin':
    pytest.skip('需要 macOS 云客户端适配', allow_module_level=True)

from zzz_od.application.charge_plan.charge_plan_app import ChargePlanApp
from zzz_od.macos.enter import MacCloudSession
from zzz_od.macos.screens import CloudCvService


def test_charge_reads_compressed_resource_bar(test_context):
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    area = test_context.screen_loader.get_area('快捷手册', '以太电池').rect
    with Image.open(Path(__file__).with_name('compendium_charge.webp')) as strip:
        frame[area.y1 : area.y2, area.x1 : area.x2] = strip
    result = CloudCvService(test_context).run_pipeline('电量检测', frame)
    assert ChargePlanApp._parse_battery_charge_ocr(result.ocr_result) == (
        142,
        2400,
        125,
    )


@pytest.mark.parametrize(
    ('mode', 'indices', 'reject'),
    [
        (InstanceRun.ALL, [2], True),
        (InstanceRun.ALL, [1, 2], True),
        (InstanceRun.CURRENT, [1, 2], False),
        (InstanceRun.ALL, [1], False),
    ],
)
def test_cloud_account_matches_current_instance(mode, indices, reject):
    accounts = SimpleNamespace(
        current_active_instance=SimpleNamespace(idx=1),
        instance_run=mode.value.value,
        instance_list_in_od=[SimpleNamespace(idx=i) for i in indices],
        current_instance_force_login=False,
    )
    ctx = SimpleNamespace(
        game_account_config=SimpleNamespace(game_region='cn'),
        one_dragon_config=accounts,
    )
    if reject:
        with pytest.raises(RuntimeError):
            MacCloudSession(ctx).validate_account()
    else:
        MacCloudSession(ctx).validate_account()


@pytest.mark.parametrize('active', [False, True])
def test_highlight_on_real_cloud_stream(active):
    filename = 'preset_active.png' if active else 'preset_inactive.png'
    with Image.open(Path(__file__).with_name(filename)) as image:
        assert CloudCvService.is_colorful(np.array(image)) is active


def test_compressed_badges_exclude_earned_level(test_context):
    frame = np.zeros((1080, 1920, 3), np.uint8)
    with Image.open(Path(__file__).with_name('strategy_badges.webp')) as strip:
        frame[206:358, 2:] = strip
    result = CloudCvService(test_context).run_pipeline('调查战略无等级圈圈', frame)
    centers = []
    for contour in result.contours:
        x, y, w, h = cv2.boundingRect(contour)
        centers.append((x + w // 2, y + h // 2))
    assert len(centers) == 5
    assert all(abs(y - 92) < 5 for _, y in centers)
    assert sorted(x for x, _ in centers) == pytest.approx(
        [88, 434, 780, 1126, 1817], abs=4
    )


def test_plain_game_context_binds_real_mac_controller_before_switch(monkeypatch, test_context):
    from zzz_od.context.zzz_context import ZContext, get_cloud_session
    from zzz_od.controller.zzz_pc_controller import ZPcController
    from zzz_od.macos.controller import MacController
    from zzz_od.operation.enter_game.open_game import OpenGame
    from zzz_od.operation.enter_game.switch_account import SwitchAccount

    # 使用真实的 Mac 驱动类型和 ZContext 装配，仅替换外设的构造及打开函数。
    ctx = object.__new__(ZContext)
    ctx.__dict__.update(vars(test_context))
    ctx.controller = None
    monkeypatch.setattr(ZPcController, '__init__', lambda self, **kwargs: None)
    ZContext.init_controller(ctx)
    assert isinstance(ctx.controller, MacController)
    session = get_cloud_session(ctx)
    assert isinstance(session, MacCloudSession)
    assert ctx.controller.cloud_session is session
    monkeypatch.setattr(ctx.controller, 'game_win', Mock(), raising=False)
    op = OpenGame(ctx)
    monkeypatch.setattr(op, 'round_success', Mock())
    op.open_game()
    ctx.controller.game_win.open.assert_called_once_with()
    switch = SwitchAccount(ctx)
    result = switch.open_menu()
    assert result.is_fail and result.status == session.account_switch_error
    ctx.controller = Mock()
    assert get_cloud_session(ctx) is None
