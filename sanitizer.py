from __future__ import annotations

import re
from dataclasses import dataclass

from .config_reader import GuardSettings

# Built-in pattern: extract leaked final reply after "Good." or "Good, <short note>." inside reasoning_content
RE_SPLIT_GOOD = re.compile(r"(?s)^(.*?Good(?:,[^\n.。！？]{0,60})?\.)\s*(.+)$")

# Built-in pattern: truncate repetition degeneration loops like:
#   <reply>\n\n&&tag&&\n\nGood.<repeat>\n\nOne.<repeat>\n\nOutput.<repeat>
# or without meme tags:
#   <reply>\n\nOne.<repeat>\n\nOutput.<repeat>\n\nDone.<repeat>
RE_DEGEN_AFTER_TAG = re.compile(
    r"(?s)^(.*?&&[A-Za-z0-9_]+&&)\s*(?:Good|One|Output|Done|Final|Emit|Single)\b[.,].*$"
)
RE_DEGEN_MULTI_MARKER = re.compile(
    r"(?s)^(.+?)\n\n(?:Good|One|Output|Done|Final|Emit|Single)\b[.,].*?"
    r"\n\n(?:One|Output|Done|Final|Emit|Single)\b[.,].*$"
)

# Built-in pattern: leaked draft thinking before \n\nGood. inside completion_text
RE_DRAFT_BEFORE_GOOD = re.compile(
    r"(?s)^(.+?)\n\n(Good(?:,[^\n.。！？]{0,60})?\.)\s*(.+)$"
)

# Built-in pattern: literal <think>...</think> or <thinking>...</thinking> blocks inside completion_text
RE_LITERAL_THINK = re.compile(r"(?is)<(?:think|thinking)>.*?</(?:think|thinking)>\s*")
RE_ORPHAN_CLOSE_THINK = re.compile(r"(?is)^.*?</(?:think|thinking)>\s*")


@dataclass(frozen=True)
class SanitizeResult:
    changed: bool
    completion_text: str
    reasoning_content: str | None
    reason: str = ""


def _truncate_degeneration(text: str) -> str:
    m_tag = RE_DEGEN_AFTER_TAG.match(text)
    if m_tag:
        return m_tag.group(1).strip()
    m_multi = RE_DEGEN_MULTI_MARKER.match(text)
    if m_multi:
        return m_multi.group(1).strip()
    return text


def sanitize_text_output(
    completion_text: str,
    reasoning_content: str | None,
    settings: GuardSettings,
) -> SanitizeResult:
    """Clean leaked thinking tags, draft preambles, or repetition loops from completion_text."""
    if not settings.enable_text_sanitize:
        return SanitizeResult(False, completion_text, reasoning_content)

    text = (completion_text or "").strip()
    if not text:
        return SanitizeResult(False, completion_text, reasoning_content)

    orig_text = text
    new_reasoning = reasoning_content
    reasons: list[str] = []

    if settings.strip_literal_think_tags:
        if re.search(r"(?i)<(?:think|thinking)>", text):
            cleaned = RE_LITERAL_THINK.sub("", text).strip()
            if cleaned != text:
                text = cleaned
                reasons.append("literal_think_tag")
        elif re.search(r"(?i)</(?:think|thinking)>", text):
            cleaned = RE_ORPHAN_CLOSE_THINK.sub("", text).strip()
            if cleaned and cleaned != text:
                text = cleaned
                reasons.append("orphan_close_think_tag")

    if settings.enable_good_delimiter_rules:
        truncated = _truncate_degeneration(text)
        if truncated != text:
            text = truncated
            reasons.append("repetition_degeneration")

        m_draft = RE_DRAFT_BEFORE_GOOD.match(text)
        if m_draft and "&&" not in m_draft.group(1):
            draft_prefix = (
                m_draft.group(1).strip() + "\n\n" + m_draft.group(2).strip()
            ).strip()
            existing_think = (new_reasoning or "").strip()
            new_reasoning = (
                f"{existing_think}\n{draft_prefix}".strip()
                if existing_think
                else draft_prefix
            )
            text = _truncate_degeneration(m_draft.group(3).strip())
            reasons.append("draft_before_good")

    for pattern in settings.custom_strip_patterns:
        cleaned = pattern.sub("", text).strip()
        if cleaned != text:
            text = cleaned
            reasons.append("custom_strip_regex")

    if text != orig_text:
        return SanitizeResult(
            changed=True,
            completion_text=text,
            reasoning_content=new_reasoning,
            reason=",".join(reasons) or "sanitized",
        )
    return SanitizeResult(False, completion_text, reasoning_content)


def rescue_text_from_reasoning(
    reasoning_content: str | None,
    settings: GuardSettings,
) -> SanitizeResult:
    """Attempt to extract a leaked final reply from reasoning_content when completion_text is empty."""
    if not settings.enable_reasoning_rescue:
        return SanitizeResult(False, "", reasoning_content)

    reasoning = (reasoning_content or "").strip()
    if not reasoning:
        return SanitizeResult(False, "", reasoning_content)

    pattern = settings.custom_rescue_pattern
    if pattern is None and settings.enable_good_delimiter_rules:
        pattern = RE_SPLIT_GOOD

    if pattern is None:
        return SanitizeResult(False, "", reasoning_content)

    match = pattern.match(reasoning)
    if not match:
        return SanitizeResult(False, "", reasoning_content)

    kept_reasoning = match.group(1).strip()
    rescued_text = match.group(2).strip()
    if not rescued_text:
        return SanitizeResult(False, "", reasoning_content)

    if settings.enable_good_delimiter_rules:
        rescued_text = _truncate_degeneration(rescued_text)

    if settings.strip_literal_think_tags and re.search(r"(?i)</?(?:think|thinking)>", rescued_text):
        rescued_text = RE_LITERAL_THINK.sub("", rescued_text).strip()
        rescued_text = re.sub(r"(?i)</?(?:think|thinking)>", "", rescued_text).strip()

    if not rescued_text:
        return SanitizeResult(False, "", reasoning_content)

    return SanitizeResult(
        changed=True,
        completion_text=rescued_text,
        reasoning_content=kept_reasoning,
        reason="rescued_from_reasoning",
    )
