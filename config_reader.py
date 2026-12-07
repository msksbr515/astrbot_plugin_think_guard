from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass(frozen=True)
class GuardSettings:
    enable: bool = True
    max_empty_retries: int = 2
    enable_stream_guard: bool = True
    enable_reasoning_rescue: bool = True
    enable_text_sanitize: bool = True
    strip_literal_think_tags: bool = True
    enable_good_delimiter_rules: bool = True
    model_keywords: tuple[str, ...] = ()
    custom_rescue_pattern: re.Pattern[str] | None = None
    custom_strip_patterns: tuple[re.Pattern[str], ...] = field(default_factory=tuple)


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
    return default


def _as_int(value: Any, default: int, *, minimum: int = 0, maximum: int = 5) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


def parse_settings(
    raw: Mapping[str, Any] | None,
    logger: Any | None = None,
) -> GuardSettings:
    cfg = raw if isinstance(raw, Mapping) else {}

    model_filter_raw = str(cfg.get("model_filter") or "").strip()
    model_keywords = tuple(
        part.strip().lower()
        for part in model_filter_raw.split(",")
        if part.strip()
    )

    custom_rescue_pattern: re.Pattern[str] | None = None
    rescue_raw = str(cfg.get("custom_rescue_regex") or "").strip()
    if rescue_raw:
        try:
            compiled = re.compile(rescue_raw, re.DOTALL)
            if compiled.groups >= 2:
                custom_rescue_pattern = compiled
            elif logger is not None:
                logger.warning(
                    "[think_guard] custom_rescue_regex must contain at least 2 capture groups; ignoring."
                )
        except re.error as exc:
            if logger is not None:
                logger.warning(f"[think_guard] Invalid custom_rescue_regex ignored: {exc}")

    strip_patterns: list[re.Pattern[str]] = []
    raw_strip_list = cfg.get("custom_strip_regexes")
    if isinstance(raw_strip_list, list):
        for item in raw_strip_list:
            pattern_text = str(item or "").strip()
            if not pattern_text:
                continue
            try:
                strip_patterns.append(re.compile(pattern_text, re.DOTALL))
            except re.error as exc:
                if logger is not None:
                    logger.warning(
                        f"[think_guard] Invalid custom_strip_regexes entry {pattern_text!r} ignored: {exc}"
                    )

    return GuardSettings(
        enable=_as_bool(cfg.get("enable"), True),
        max_empty_retries=_as_int(cfg.get("max_empty_retries"), 2, minimum=0, maximum=5),
        enable_stream_guard=_as_bool(cfg.get("enable_stream_guard"), True),
        enable_reasoning_rescue=_as_bool(cfg.get("enable_reasoning_rescue"), True),
        enable_text_sanitize=_as_bool(cfg.get("enable_text_sanitize"), True),
        strip_literal_think_tags=_as_bool(cfg.get("strip_literal_think_tags"), True),
        enable_good_delimiter_rules=_as_bool(cfg.get("enable_good_delimiter_rules"), True),
        model_keywords=model_keywords,
        custom_rescue_pattern=custom_rescue_pattern,
        custom_strip_patterns=tuple(strip_patterns),
    )
