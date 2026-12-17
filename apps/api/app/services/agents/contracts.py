from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class AgentResult:
    artifact_type: str
    payload: dict[str, Any]
    confidence: float = 1.0
    message: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)


class Agent:
    """Agent 只接收普通数据并返回产物；不直接写正式课程表。"""

    agent_type = "agent"
    artifact_type = "artifact"

    def execute(self, payload: dict[str, Any]) -> AgentResult:
        raise NotImplementedError
