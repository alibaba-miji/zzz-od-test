"""普通控制器的 Operation 截图契约，在各平台执行。"""

from types import SimpleNamespace
from unittest.mock import Mock

from one_dragon.base.controller.controller_base import ControllerBase
from one_dragon.base.operation.operation import Operation
from one_dragon.base.operation.operation_node import OperationNode


def test_controller_without_capture_policy_still_runs_node_on_empty_frame():
    controller = object.__new__(ControllerBase)
    controller.screenshot = Mock(return_value=(1.0, None))
    op = Operation(SimpleNamespace(controller=controller))
    handle = Mock(return_value=op.round_success())
    op._current_node = OperationNode('检查', handle)

    assert op._execute_one_round().is_success
    handle.assert_called_once_with(op)
    controller.screenshot.assert_called_once()
