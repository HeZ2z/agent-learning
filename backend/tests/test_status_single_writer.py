"""单一写入口回归测试：运行时代码不得绕过 orchestration 写 run/task 状态。

模型层（构造时 ``status=...``）和测试层不受限制；服务与 worker 代码
必须使用 ``apply_run_transition`` / ``apply_task_transition`` 等 helper。
"""

from __future__ import annotations

import re
from pathlib import Path


_RUNTIME_ROOT = Path(__file__).resolve().parents[1] / "app"

# run.status = ... / task.status = ... (but not `run.status == ...`)
_DIRECT_STATUS_WRITE = re.compile(
    r"\b(?:run|task|agent_run|agent_task|fresh_run|fresh_task|row"
    r"|critic_task|revision_task|council_task)\.status\s*=(?!=)"
)


def _runtime_sources() -> list[Path]:
    sources = [
        path
        for path in (_RUNTIME_ROOT / "agent_runtime").rglob("*.py")
        if "orchestration" not in path.parts
    ]
    sources.append(_RUNTIME_ROOT / "services" / "governance.py")
    return sources


def test_no_direct_status_writes_outside_orchestration() -> None:
    """运行时状态写入必须经过 orchestration 的 transition helpers。"""
    offenders: list[str] = []
    for path in _runtime_sources():
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if _DIRECT_STATUS_WRITE.search(line):
                offenders.append(f"{path.relative_to(_RUNTIME_ROOT)}:{lineno}: {line.strip()}")

    assert not offenders, (
        "Direct status writes must route through orchestration helpers:\n"
        + "\n".join(offenders)
    )
