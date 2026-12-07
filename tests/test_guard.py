from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _install_fake_astrbot_if_needed():
    if "astrbot.core.provider.sources.openai_source" in sys.modules:
        return
    try:
        import astrbot.core.provider.sources.openai_source  # noqa: F401
        return
    except ImportError:
        pass

    class FakeLogger:
        def info(self, msg): pass
        def warning(self, msg): pass

    class FakeMessageChain:
        def __init__(self, text=""):
            self._text = text
        def message(self, text):
            self._text = text
            return self
        def get_plain_text(self):
            return self._text

    class FakeProviderOpenAIOfficial:
        model_name = "deepseek-flash"
        async def text_chat(self, *args, **kwargs):
            raise NotImplementedError
        async def text_chat_stream(self, *args, **kwargs):
            raise NotImplementedError
            yield

    for name in (
        "astrbot",
        "astrbot.api",
        "astrbot.core",
        "astrbot.core.message",
        "astrbot.core.message.message_event_result",
        "astrbot.core.provider",
        "astrbot.core.provider.sources",
        "astrbot.core.provider.sources.openai_source",
    ):
        if name not in sys.modules:
            sys.modules[name] = types.ModuleType(name)

    sys.modules["astrbot.api"].logger = FakeLogger()
    sys.modules["astrbot.core.message.message_event_result"].MessageChain = FakeMessageChain
    sys.modules["astrbot.core.provider.sources.openai_source"].ProviderOpenAIOfficial = FakeProviderOpenAIOfficial


class FakeResp:
    def __init__(
        self,
        *,
        completion_text="",
        reasoning_content=None,
        tools_call_name=None,
        tools_call_args=None,
        is_chunk=False,
        role="assistant",
    ):
        self.role = role
        self.completion_text = completion_text
        self.reasoning_content = reasoning_content
        self.tools_call_name = tools_call_name or []
        self.tools_call_args = tools_call_args or []
        self.is_chunk = is_chunk
        self.result_chain = None


_install_fake_astrbot_if_needed()

if "think_guard_pkg" not in sys.modules:
    pkg = types.ModuleType("think_guard_pkg")
    pkg.__path__ = [str(ROOT)]
    sys.modules["think_guard_pkg"] = pkg

for mod_name in ("config_reader", "sanitizer", "stats", "guard"):
    full = f"think_guard_pkg.{mod_name}"
    if full not in sys.modules:
        spec = importlib.util.spec_from_file_location(full, ROOT / f"{mod_name}.py")
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full] = mod
        spec.loader.exec_module(mod)

from astrbot.core.provider.sources.openai_source import ProviderOpenAIOfficial  # noqa: E402
from think_guard_pkg.config_reader import parse_settings  # noqa: E402
from think_guard_pkg.guard import (  # noqa: E402
    GuardController,
    install_guard,
    uninstall_guard,
)


class TestGuard(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        uninstall_guard()
        self._orig_tc = ProviderOpenAIOfficial.text_chat
        self._orig_stream = ProviderOpenAIOfficial.text_chat_stream

    def tearDown(self):
        uninstall_guard()
        ProviderOpenAIOfficial.text_chat = self._orig_tc
        ProviderOpenAIOfficial.text_chat_stream = self._orig_stream

    async def test_non_stream_retries_and_recovers(self):
        calls = 0

        async def fake_tc(self, *args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                return FakeResp(completion_text="", reasoning_content="draft\n\nGood.漏掉的正文")
            return FakeResp(completion_text="重试成功后的回复", reasoning_content="ok")

        ProviderOpenAIOfficial.text_chat = fake_tc
        ctrl = GuardController(parse_settings({"max_empty_retries": 2}))
        install_guard(ctrl)

        provider = ProviderOpenAIOfficial.__new__(ProviderOpenAIOfficial)
        provider.model_name = "deepseek-flash"
        resp = await provider.text_chat(prompt="hi")
        self.assertEqual(calls, 2)
        self.assertEqual(resp.completion_text, "重试成功后的回复")
        self.assertEqual(ctrl.stats.empty_retries, 1)
        self.assertEqual(ctrl.stats.retry_recovered, 1)

    async def test_non_stream_rescues_after_exhausted_retries(self):
        calls = 0

        async def fake_tc(self, *args, **kwargs):
            nonlocal calls
            calls += 1
            return FakeResp(completion_text="", reasoning_content="thought.\n\nGood.兜底救回的正文")

        ProviderOpenAIOfficial.text_chat = fake_tc
        ctrl = GuardController(parse_settings({"max_empty_retries": 1}))
        install_guard(ctrl)

        provider = ProviderOpenAIOfficial.__new__(ProviderOpenAIOfficial)
        provider.model_name = "deepseek-flash"
        resp = await provider.text_chat(prompt="hi")
        self.assertEqual(calls, 2)
        self.assertEqual(resp.completion_text, "兜底救回的正文")
        self.assertEqual(ctrl.stats.reasoning_rescued, 1)

    async def test_tool_calls_never_retried(self):
        calls = 0

        async def fake_tc(self, *args, **kwargs):
            nonlocal calls
            calls += 1
            return FakeResp(
                completion_text="",
                reasoning_content="call tool",
                tools_call_name=["future_task"],
                tools_call_args=[{"action": "list"}],
            )

        ProviderOpenAIOfficial.text_chat = fake_tc
        ctrl = GuardController(parse_settings({"max_empty_retries": 2}))
        install_guard(ctrl)

        provider = ProviderOpenAIOfficial.__new__(ProviderOpenAIOfficial)
        provider.model_name = "deepseek-flash"
        resp = await provider.text_chat(prompt="hi")
        self.assertEqual(calls, 1)
        self.assertEqual(resp.tools_call_name, ["future_task"])
        self.assertEqual(ctrl.stats.empty_retries, 0)

    async def test_stream_retries_when_zero_text_chunks(self):
        calls = 0

        async def fake_stream(self, *args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                yield FakeResp(completion_text="", reasoning_content="draft", is_chunk=True)
                yield FakeResp(
                    completion_text="",
                    reasoning_content="draft\n\nGood.被吞的正文",
                    is_chunk=False,
                )
            else:
                yield FakeResp(completion_text="流式", is_chunk=True)
                yield FakeResp(completion_text="恢复", is_chunk=True)
                yield FakeResp(completion_text="流式恢复", reasoning_content="ok", is_chunk=False)

        ProviderOpenAIOfficial.text_chat_stream = fake_stream
        ctrl = GuardController(parse_settings({"max_empty_retries": 2, "enable_stream_guard": True}))
        install_guard(ctrl)

        provider = ProviderOpenAIOfficial.__new__(ProviderOpenAIOfficial)
        provider.model_name = "deepseek-flash"
        out = [item async for item in provider.text_chat_stream(prompt="hi")]
        self.assertEqual(calls, 2)
        self.assertEqual(out[-1].completion_text, "流式恢复")
        self.assertEqual(ctrl.stats.empty_retries, 1)
        self.assertEqual(ctrl.stats.retry_recovered, 1)

    async def test_model_filter_skips_unmatched_models(self):
        calls = 0

        async def fake_tc(self, *args, **kwargs):
            nonlocal calls
            calls += 1
            return FakeResp(completion_text="", reasoning_content="draft\n\nGood.不应触发")

        ProviderOpenAIOfficial.text_chat = fake_tc
        ctrl = GuardController(parse_settings({"model_filter": "deepseek,qwq"}))
        install_guard(ctrl)

        provider = ProviderOpenAIOfficial.__new__(ProviderOpenAIOfficial)
        provider.model_name = "gpt-4o"
        resp = await provider.text_chat(prompt="hi")
        self.assertEqual(calls, 1)
        self.assertEqual(resp.completion_text, "")


if __name__ == "__main__":
    unittest.main()
