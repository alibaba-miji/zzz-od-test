"""云大厅和游戏使用同一 Operation，截图脚本不接触本机窗口。"""

from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image
from test.harness.fixture_controller import (
    FixtureController,
    WatchdogOperationMixin,
    enter_running_state,
    fast_sleep,
    reset_running_state,
)

from one_dragon.base.operation.operation_round_result import OperationRoundResultEnum
from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_loader import ScreenContext
from zzz_od.macos import enter
from zzz_od.macos.screens import CloudScreenContext
from zzz_od.operation.back_to_normal_world import BackToNormalWorld
from zzz_od.operation.enter_game.enter_game import EnterGame
from zzz_od.operation.enter_game.open_game import OpenGame
from zzz_od.operation.enter_game.switch_account import SwitchAccount


class _Enter(WatchdogOperationMixin, EnterGame):
    pass


@pytest.fixture
def cloud(test_context, monkeypatch):
    loader = CloudScreenContext()
    loader.reload()
    ctrl = FixtureController(test_context)
    monkeypatch.setattr(test_context, 'controller', ctrl)
    monkeypatch.setattr(test_context, 'screen_loader', loader)
    monkeypatch.setattr(ctrl, 'cloud_session', enter.MacCloudSession(test_context), raising=False)
    return test_context, ctrl


def test_cloud_compendium_matches_only_selected_tab(cloud):
    ctx, _ = cloud
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    area = ctx.screen_loader.get_area('快捷手册', 'TAB列表').rect
    with Image.open(Path(__file__).with_name('compendium_daily.webp')) as strip:
        frame[area.y1 : area.y2, area.x1 : area.x2] = strip
    matches = [
        tab
        for tab in ('目标', '日常', '训练', '作战', '战术')
        if screen_utils.is_target_screen(ctx, frame, f'快捷手册-{tab}')
    ]
    assert matches == ['日常']


@pytest.mark.parametrize(
    'filename,page,marker',
    [
        ('session_support.webp', '云绝区零-代理人加入队伍', '加入队伍'),
        ('session_result.webp', '云绝区零-式舆挑战结果', '挑战结果'),
        ('session_preparation.webp', '云绝区零-式舆防线准备', '挑战目标'),
    ],
)
def test_session_resumes_only_on_known_ingame_panels(cloud, filename, page, marker):
    ctx, _ = cloud
    with Image.open(Path(__file__).with_name(filename)) as im:
        frame = np.array(im.convert('RGB'))
    assert enter.session_screen(ctx, frame) == page
    area = ctx.screen_loader.get_area(page, marker).rect
    other_frame = frame.copy()
    other_frame[area.y1 : area.y2, area.x1 : area.x2] = 0
    assert not screen_utils.is_target_screen(ctx, other_frame, page)


def test_running_battle_is_an_open_session(cloud):
    ctx, ctrl = cloud
    image = ctx.load_screen('战斗画面', '精英')
    assert enter.session_screen(ctx, image) == '战斗画面'
    op = EnterGame(ctx)
    op._init_before_execute()
    op.last_screenshot = image
    result = op.check_screen()
    assert result.result == OperationRoundResultEnum.SUCCESS
    assert result.status == '战斗画面'
    assert not ctrl.recorded_clicks


def test_hollow_grid_can_resume_without_logging_in(cloud):
    ctx, _ = cloud
    image = np.zeros((1080, 1920, 3), np.uint8)
    area = ctx.screen_loader.get_area('零号空洞-事件', '背包')
    with Image.open(Path(__file__).with_name('hollow_bag.webp')) as strip:
        image[area.y1 : area.y2, area.x1 : area.x2] = strip
    assert enter.session_screen(ctx, image) == '零号空洞-事件'


def test_cloud_hunt_starts_battle_only_with_boss_gauge(cloud):
    ctx, _ = cloud
    image = np.zeros((1080, 1920, 3), np.uint8)
    area = ctx.screen_loader.get_area('恶名狩猎', '标识-BOSS血条')
    with Image.open(Path(__file__).with_name('notorious_boss_gauge.webp')) as strip:
        image[area.y1 : area.y2, area.x1 : area.x2] = strip
    assert (
        screen_utils.find_area_in_screen(ctx, image, area)
        == screen_utils.FindAreaResultEnum.TRUE
    )
    for other in [
        ctx.load_screen('大世界', '普通'),
        ctx.load_screen('战斗画面', '默认'),
    ]:
        assert (
            screen_utils.find_area_in_screen(ctx, other, area)
            == screen_utils.FindAreaResultEnum.FALSE
        )


def test_cloud_matching_keeps_shared_screen_data(cloud):
    ctx, _ = cloud
    original = ScreenContext()
    original.reload()
    for page in ('恶名狩猎', '快捷手册-日常', '迷失之地-入口-周期'):
        assert (
            ctx.screen_loader.get_screen(page).to_dict()
            == original.get_screen(page).to_dict()
        )


def test_return_from_battle_defeat(cloud):
    ctx, ctrl = cloud
    ctrl.set_phases(
        [
            {
                'frame': ('迷失之地-战斗失败', '撤退'),
                'exit': ('on_click_in', '迷失之地-战斗失败', '按钮-撤退'),
            },
            {'frame': ('大世界', '普通')},
        ]
    )
    op = BackToNormalWorld(ctx)
    enter_running_state(ctx)
    try:
        with fast_sleep(op):
            result = op.execute()
    finally:
        reset_running_state(ctx, op)
    assert result.success and result.status == '大世界-普通'
    assert len(ctrl.recorded_clicks) == 1
    assert ctrl.click_hit_area('迷失之地-战斗失败', '按钮-撤退')


def test_cloud_periodic_entry_can_switch_to_standard(cloud):
    ctx, _ = cloud
    image = np.zeros((1080, 1920, 3), np.uint8)
    area = ctx.screen_loader.get_area('迷失之地-入口-周期', '按钮-常规')
    with Image.open(Path(__file__).with_name('lost_void_standard_tab.webp')) as strip:
        image[area.y1 : area.y2, area.x1 : area.x2] = strip
    assert (
        screen_utils.find_area_in_screen(ctx, image, area)
        == screen_utils.FindAreaResultEnum.TRUE
    )


@pytest.mark.parametrize(
    'steps',
    [
        [
            (enter.IDLE, '普通', '退出游戏'),
            (enter.HOME, '普通', '开始游戏'),
            ('打开游戏', 'ready', '点击进入游戏'),
        ],
        [
            (enter.DAILY_GIFT, '普通', '关闭赠送提示'),
            (enter.HOME, '普通', '开始游戏'),
            ('打开游戏', 'ready', '点击进入游戏'),
            (enter.MONTHLY, '普通', '今日到账'),
        ],
        [('菜单', '菜单', '返回')],
        [('地图', '区域选择', '左上角返回')],
        [('快捷手册-日常', '默认', '按钮-关闭')],
        [],
    ],
    ids=[
        'reconnect',
        'first-login-today',
        'menu',
        'map',
        'compendium',
        'already-in-world',
    ],
)
def test_enter_reaches_world(cloud, steps):
    ctx, ctrl = cloud
    phases = [
        {'frame': (page, frame), 'exit': ('on_click_in', page, button)}
        for page, frame, button in steps
    ]
    ctrl.set_phases([*phases, {'frame': ('大世界', '普通')}])
    op = _Enter(ctx)
    op._init_watchdog()
    enter_running_state(ctx)
    try:
        with fast_sleep(op):
            result = op.execute()
    finally:
        reset_running_state(ctx, op)
    assert result.success and result.status == '大世界-普通'
    assert len(ctrl.recorded_clicks) == len(steps)
    assert all(ctrl.click_hit_area(page, button) for page, _, button in steps)


@pytest.mark.parametrize('page', list(enter.ENTRY_ACTIONS))
def test_client_pages_are_distinct(cloud, page):
    ctx, _ = cloud
    image = ctx.load_screen(page, '普通')
    assert screen_utils.is_target_screen(ctx, image, page)
    for other in enter.ENTRY_ACTIONS.keys() - {page}:
        assert not screen_utils.is_target_screen(ctx, image, other)
    assert not screen_utils.is_target_screen(
        ctx, ctx.load_screen('大世界', '普通'), page
    )


@pytest.mark.parametrize('forced', [False, True])
def test_unknown_or_forced_login_sends_no_input(cloud, forced):
    ctx, ctrl = cloud
    op = EnterGame(ctx)
    op._init_before_execute()
    op.force_login = forced
    op.last_screenshot = np.zeros((1080, 1920, 3), dtype=np.uint8)
    with fast_sleep(op):
        result = op.check_screen()
    expected = (
        OperationRoundResultEnum.FAIL if forced else OperationRoundResultEnum.RETRY
    )
    assert result.result == expected
    assert not ctrl.recorded_clicks and not ctrl.recorded_inputs


@pytest.mark.parametrize('recovered', [False, True])
def test_entry_waits_for_fresh_frame_after_launcher_recovers_focus(cloud, monkeypatch, recovered):
    ctx, ctrl = cloud
    op = EnterGame(ctx)
    op._init_before_execute()
    op.last_screenshot = None
    monkeypatch.setattr(ctrl.game_win, 'recover_entry_focus', lambda: recovered, raising=False)
    with fast_sleep(op):
        result = op.check_screen()
    assert result.result == OperationRoundResultEnum.RETRY
    assert result.status == ('切回云客户端，等待窗口画面' if recovered else '云游戏窗口不可见或没有有效画面')
    assert not ctrl.recorded_clicks and not ctrl.recorded_inputs


def test_cloud_open_uses_window_and_skips_native_hdr(cloud, monkeypatch):
    ctx, controller = cloud
    open_window = Mock()
    monkeypatch.setattr(controller.game_win, 'open', open_window, raising=False)
    monkeypatch.setattr(controller, 'init_game_win', Mock(), raising=False)
    monkeypatch.setattr(controller, 'active_window', Mock())
    disable_hdr = Mock()
    enable_hdr = Mock()
    monkeypatch.setattr('zzz_od.operation.enter_game.open_game.DisableAutoHDR', disable_hdr)
    monkeypatch.setattr('zzz_od.operation.enter_game.open_game.EnableAutoHDR', enable_hdr)
    op = OpenGame(ctx)
    with fast_sleep(op):
        assert op.open_game().is_success
        assert op.wait_game().is_success
    open_window.assert_called_once_with()
    controller.active_window.assert_called_once_with()
    disable_hdr.assert_not_called()
    enable_hdr.assert_not_called()


def test_cloud_switch_refuses_before_menu_or_login(cloud):
    ctx, controller = cloud
    op = SwitchAccount(ctx)
    assert not op.need_check_game_win
    result = op.open_menu()
    assert result.is_fail and result.status == '云客户端仅支持当前已登录账号'
    assert not controller.recorded_clicks and not controller.recorded_inputs
