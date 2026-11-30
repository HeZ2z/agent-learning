"""AgentTask 纯函数状态机测试。

覆盖：
- 合法迁移（pending_dependencies → queued → running → 终态）
- 非法迁移抛出 ``ValueError``
- 终态不可取消
"""

from __future__ import annotations

import pytest

from app.agent_runtime.orchestration._task_state_machine import (
    active_statuses,
    assert_can_cancel,
    is_active,
    is_terminal,
    terminal_statuses,
    transition_task,
)
from app.models.runtime import AgentTaskStatus


LEGAL_TRANSITIONS: tuple[tuple[AgentTaskStatus, AgentTaskStatus], ...] = (
    (AgentTaskStatus.PENDING_DEPENDENCIES, AgentTaskStatus.QUEUED),
    (AgentTaskStatus.PENDING_DEPENDENCIES, AgentTaskStatus.RUNNING),
    (AgentTaskStatus.PENDING_DEPENDENCIES, AgentTaskStatus.SKIPPED),
    (AgentTaskStatus.PENDING_DEPENDENCIES, AgentTaskStatus.FAILED),
    (AgentTaskStatus.PENDING_DEPENDENCIES, AgentTaskStatus.CANCELLED),
    (AgentTaskStatus.QUEUED, AgentTaskStatus.RUNNING),
    (AgentTaskStatus.QUEUED, AgentTaskStatus.SKIPPED),
    (AgentTaskStatus.QUEUED, AgentTaskStatus.FAILED),
    (AgentTaskStatus.QUEUED, AgentTaskStatus.CANCELLED),
    (AgentTaskStatus.RUNNING, AgentTaskStatus.RUNNING),
    (AgentTaskStatus.RUNNING, AgentTaskStatus.COMPLETED),
    (AgentTaskStatus.RUNNING, AgentTaskStatus.FAILED),
    (AgentTaskStatus.RUNNING, AgentTaskStatus.SKIPPED),
    (AgentTaskStatus.RUNNING, AgentTaskStatus.CANCELLED),
)


class TestTaskStateMachine:
    """AgentTask 状态机合法迁移与状态分类。"""

    @pytest.mark.parametrize(("current", "target"), LEGAL_TRANSITIONS)
    def test_legal_transition(self, current: AgentTaskStatus, target: AgentTaskStatus) -> None:
        assert transition_task(current, target) == target

    def test_running_reentry_is_idempotent(self) -> None:
        assert transition_task(AgentTaskStatus.RUNNING, AgentTaskStatus.RUNNING) == (
            AgentTaskStatus.RUNNING
        )

    def test_partition_covers_all_statuses(self) -> None:
        assert terminal_statuses() | active_statuses() == set(AgentTaskStatus)
        assert terminal_statuses().isdisjoint(active_statuses())

    def test_terminal_statuses(self) -> None:
        expected = {
            AgentTaskStatus.COMPLETED,
            AgentTaskStatus.FAILED,
            AgentTaskStatus.SKIPPED,
            AgentTaskStatus.CANCELLED,
        }
        assert terminal_statuses() == expected
        for status in expected:
            assert is_terminal(status)
            assert not is_active(status)

    def test_active_statuses(self) -> None:
        expected = {
            AgentTaskStatus.PENDING_DEPENDENCIES,
            AgentTaskStatus.QUEUED,
            AgentTaskStatus.RUNNING,
        }
        assert active_statuses() == expected
        for status in expected:
            assert is_active(status)
            assert not is_terminal(status)

    @pytest.mark.parametrize(
        ("current", "target"),
        [
            (AgentTaskStatus.COMPLETED, AgentTaskStatus.RUNNING),
            (AgentTaskStatus.COMPLETED, AgentTaskStatus.COMPLETED),
            (AgentTaskStatus.FAILED, AgentTaskStatus.RUNNING),
            (AgentTaskStatus.SKIPPED, AgentTaskStatus.QUEUED),
            (AgentTaskStatus.CANCELLED, AgentTaskStatus.CANCELLED),
            (AgentTaskStatus.PENDING_DEPENDENCIES, AgentTaskStatus.COMPLETED),
            (AgentTaskStatus.QUEUED, AgentTaskStatus.COMPLETED),
            (AgentTaskStatus.QUEUED, AgentTaskStatus.QUEUED),
            (AgentTaskStatus.RUNNING, AgentTaskStatus.QUEUED),
        ],
    )
    def test_illegal_transition_raises(
        self,
        current: AgentTaskStatus,
        target: AgentTaskStatus,
    ) -> None:
        with pytest.raises(ValueError, match="Illegal AgentTask transition"):
            transition_task(current, target)


class TestTaskCancellation:
    """终态任务不可取消。"""

    @pytest.mark.parametrize("status", sorted(terminal_statuses(), key=lambda item: item.value))
    def test_terminal_cannot_cancel(self, status: AgentTaskStatus) -> None:
        with pytest.raises(ValueError, match="Cannot cancel AgentTask"):
            assert_can_cancel(status)

    @pytest.mark.parametrize("status", sorted(active_statuses(), key=lambda item: item.value))
    def test_active_can_cancel(self, status: AgentTaskStatus) -> None:
        assert_can_cancel(status)

