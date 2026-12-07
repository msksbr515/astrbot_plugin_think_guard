from __future__ import annotations

from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star
from astrbot.core.config import AstrBotConfig

from .config_reader import parse_settings
from .guard import GuardController, install_guard, uninstall_guard


class ThinkGuardPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig | None = None) -> None:
        super().__init__(context)
        self.config = config
        self._settings = parse_settings(config, logger=self.logger)
        self._controller = GuardController(self._settings)
        install_guard(self._controller)

    @filter.command("think_guard")
    async def think_guard_status(self, event: AstrMessageEvent):
        """查看 Think Guard 运行状态与拦截统计"""
        s = self._settings
        models = ", ".join(s.model_keywords) if s.model_keywords else "全部 OpenAI 兼容模型"
        text = (
            "Think Guard 运行状态\n"
            f"- 启用状态: {'开启' if s.enable else '关闭'}\n"
            f"- 生效模型: {models}\n"
            f"- 空正文重试次数: {s.max_empty_retries}（流式保护: {'开' if s.enable_stream_guard else '关'}）\n"
            f"- 思考区兜底提取: {'开' if s.enable_reasoning_rescue else '关'}\n"
            f"- 正文泄漏清洗: {'开' if s.enable_text_sanitize else '关'}\n"
            "---\n"
            f"{self._controller.stats.summary_text()}"
        )
        yield event.plain_result(text)

    async def terminate(self) -> None:
        uninstall_guard()
