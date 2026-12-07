from __future__ import annotations

from dataclasses import dataclass


@dataclass
class GuardStats:
    inspected_calls: int = 0
    empty_retries: int = 0
    retry_recovered: int = 0
    reasoning_rescued: int = 0
    text_sanitized: int = 0

    def summary_text(self) -> str:
        return (
            f"已检查回复: {self.inspected_calls}\n"
            f"空正文触发重试: {self.empty_retries}（重试直接恢复: {self.retry_recovered}）\n"
            f"从思考区兜底提取: {self.reasoning_rescued}\n"
            f"正文思考泄漏清洗: {self.text_sanitized}"
        )
