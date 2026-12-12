"""验证云流识别与单个已登录账号的运行前提。"""

import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from PIL import Image

from one_dragon.base.config.one_dragon_config import InstanceRun

if sys.platform != 'darwin':
    pytest.skip('需要 macOS 云客户端适配', allow_module_level=True)

from zzz_od.application.charge_plan.charge_plan_app import ChargePlanApp
from zzz_od.macos.context import CloudCvService, MacCloudContext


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
            MacCloudContext.check_cloud_account(ctx)
    else:
        MacCloudContext.check_cloud_account(ctx)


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
