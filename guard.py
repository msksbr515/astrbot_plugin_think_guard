from __future__ import annotations

import functools
from typing import Any

from astrbot.api import logger
from astrbot.core.message.message_event_result import MessageChain
from astrbot.core.provider.sources.openai_source import ProviderOpenAIOfficial

from .config_reader import GuardSettings
from .sanitizer import rescue_text_from_reasoning, sanitize_text_output
from .stats import GuardStats


def _set_resp_text(resp: Any, text: str) -> None:
    if resp.result_chain is None:
        resp.result_chain = MessageChain().message(text)
    resp.completion_text = text


def _has_tool_calls(resp: Any) -> bool:
    return bool(getattr(resp, "tools_call_name", None) or getattr(resp, "tools_call_args", None))


def _resolve_model_name(provider: Any, kwargs: dict[str, Any]) -> str:
    model = kwargs.get("model")
    if isinstance(model, str) and model.strip():
        return model.strip().lower()
    for attr in ("model_name", "model"):
        val = getattr(provider, attr, None)
        if isinstance(val, str) and val.strip():
            return val.strip().lower()
    cfg = getattr(provider, "provider_config", None)
    if isinstance(cfg, dict):
        val = cfg.get("model")
        if isinstance(val, str) and val.strip():
            return val.strip().lower()
    return ""


class GuardController:
    def __init__(self, settings: GuardSettings) -> None:
        self.settings = settings
        self.stats = GuardStats()

    def matches_model(self, provider: Any, kwargs: dict[str, Any]) -> bool:
        if not self.settings.enable:
            return False
        if not self.settings.model_keywords:
            return True
        model_name = _resolve_model_name(provider, kwargs)
        return any(kw in model_name for kw in self.settings.model_keywords)

    def should_handle_non_stream(self, provider: Any, kwargs: dict[str, Any]) -> bool:
        return self.matches_model(provider, kwargs)

    def should_handle_stream(self, provider: Any, kwargs: dict[str, Any]) -> bool:
        return self.settings.enable_stream_guard and self.matches_model(provider, kwargs)

    def is_empty_text_with_reasoning(self, resp: Any) -> bool:
        if resp is None or getattr(resp, "role", None) == "err":
            return False
        if _has_tool_calls(resp):
            return False
        has_text = bool((getattr(resp, "completion_text", None) or "").strip())
        has_reasoning = bool((getattr(resp, "reasoning_content", None) or "").strip())
        return (not has_text) and has_reasoning

    def postprocess_response(self, resp: Any) -> None:
        if resp is None or getattr(resp, "role", None) == "err" or _has_tool_calls(resp):
            return

        self.stats.inspected_calls += 1
        cur_text = (getattr(resp, "completion_text", None) or "").strip()
        cur_reasoning = getattr(resp, "reasoning_content", None)

        if not cur_text and (cur_reasoning or "").strip():
            rescued = rescue_text_from_reasoning(cur_reasoning, self.settings)
            if rescued.changed:
                resp.reasoning_content = rescued.reasoning_content
                _set_resp_text(resp, rescued.completion_text)
                self.stats.reasoning_rescued += 1
                logger.warning(
                    f"[think_guard] Rescued reply from reasoning_content "
                    f"({rescued.reason}): {rescued.completion_text[:60]!r}"
                )
            return

        if cur_text:
            sanitized = sanitize_text_output(cur_text, cur_reasoning, self.settings)
            if sanitized.changed:
                resp.reasoning_content = sanitized.reasoning_content
                _set_resp_text(resp, sanitized.completion_text)
                self.stats.text_sanitized += 1
                logger.warning(
                    f"[think_guard] Cleaned completion_text ({sanitized.reason}): "
                    f"{len(cur_text)}c -> {len(sanitized.completion_text)}c"
                )


_ACTIVE_CONTROLLER: GuardController | None = None


def get_active_controller() -> GuardController | None:
    return _ACTIVE_CONTROLLER


def install_guard(controller: GuardController) -> None:
    global _ACTIVE_CONTROLLER
    _ACTIVE_CONTROLLER = controller

    orig_text_chat = ProviderOpenAIOfficial.text_chat
    if not getattr(orig_text_chat, "_think_guard_wrapped", False):

        @functools.wraps(orig_text_chat)
        async def wrapped_text_chat(self: Any, *args: Any, **kwargs: Any) -> Any:
            active = _ACTIVE_CONTROLLER
            if active is None or not active.should_handle_non_stream(self, kwargs):
                return await orig_text_chat(self, *args, **kwargs)

            resp = await orig_text_chat(self, *args, **kwargs)
            attempt = 0
            retried = False
            while (
                attempt < active.settings.max_empty_retries
                and active.is_empty_text_with_reasoning(resp)
            ):
                attempt += 1
                retried = True
                active.stats.empty_retries += 1
                logger.warning(
                    f"[think_guard] Empty completion_text with reasoning_content "
                    f"(len={len(resp.reasoning_content or '')}); retrying "
                    f"({attempt}/{active.settings.max_empty_retries})..."
                )
                resp = await orig_text_chat(self, *args, **kwargs)

            if retried and resp is not None and (getattr(resp, "completion_text", None) or "").strip():
                active.stats.retry_recovered += 1

            active.postprocess_response(resp)
            return resp

        wrapped_text_chat._think_guard_wrapped = True  # type: ignore[attr-defined]
        wrapped_text_chat._think_guard_orig = orig_text_chat  # type: ignore[attr-defined]
        ProviderOpenAIOfficial.text_chat = wrapped_text_chat  # type: ignore[method-assign]

    orig_stream = ProviderOpenAIOfficial.text_chat_stream
    if not getattr(orig_stream, "_think_guard_wrapped", False):

        @functools.wraps(orig_stream)
        async def wrapped_text_chat_stream(self: Any, *args: Any, **kwargs: Any):
            active = _ACTIVE_CONTROLLER
            if active is None or not active.should_handle_stream(self, kwargs):
                async for item in orig_stream(self, *args, **kwargs):
                    yield item
                return

            attempt = 0
            retried = False
            while True:
                saw_text_chunk = False
                final_resp = None

                async for item in orig_stream(self, *args, **kwargs):
                    if getattr(item, "is_chunk", False):
                        if (getattr(item, "completion_text", None) or "").strip():
                            saw_text_chunk = True
                        yield item
                    else:
                        final_resp = item

                if final_resp is None:
                    return

                if (
                    not saw_text_chunk
                    and attempt < active.settings.max_empty_retries
                    and active.is_empty_text_with_reasoning(final_resp)
                ):
                    attempt += 1
                    retried = True
                    active.stats.empty_retries += 1
                    logger.warning(
                        f"[think_guard] Streaming returned empty completion_text with "
                        f"reasoning_content (len={len(final_resp.reasoning_content or '')}); "
                        f"retrying ({attempt}/{active.settings.max_empty_retries})..."
                    )
                    continue

                if (
                    retried
                    and (getattr(final_resp, "completion_text", None) or "").strip()
                ):
                    active.stats.retry_recovered += 1

                active.postprocess_response(final_resp)
                yield final_resp
                return

        wrapped_text_chat_stream._think_guard_wrapped = True  # type: ignore[attr-defined]
        wrapped_text_chat_stream._think_guard_orig = orig_stream  # type: ignore[attr-defined]
        ProviderOpenAIOfficial.text_chat_stream = wrapped_text_chat_stream  # type: ignore[method-assign]

    logger.info(
        "[think_guard] Guard installed "
        f"(enable={controller.settings.enable}, "
        f"max_empty_retries={controller.settings.max_empty_retries}, "
        f"stream={controller.settings.enable_stream_guard})."
    )


def uninstall_guard() -> None:
    global _ACTIVE_CONTROLLER
    _ACTIVE_CONTROLLER = None

    cur_text_chat = ProviderOpenAIOfficial.text_chat
    if getattr(cur_text_chat, "_think_guard_wrapped", False) and hasattr(
        cur_text_chat, "_think_guard_orig"
    ):
        ProviderOpenAIOfficial.text_chat = cur_text_chat._think_guard_orig  # type: ignore[method-assign]

    cur_stream = ProviderOpenAIOfficial.text_chat_stream
    if getattr(cur_stream, "_think_guard_wrapped", False) and hasattr(
        cur_stream, "_think_guard_orig"
    ):
        ProviderOpenAIOfficial.text_chat_stream = cur_stream._think_guard_orig  # type: ignore[method-assign]

    logger.info("[think_guard] Guard uninstalled.")
