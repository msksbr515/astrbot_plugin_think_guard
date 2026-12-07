from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_pkg():
    if "think_guard_pkg" in sys.modules:
        return sys.modules["think_guard_pkg"]
    pkg = types.ModuleType("think_guard_pkg")
    pkg.__path__ = [str(ROOT)]
    sys.modules["think_guard_pkg"] = pkg
    for mod_name in ("config_reader", "sanitizer", "stats"):
        spec = importlib.util.spec_from_file_location(
            f"think_guard_pkg.{mod_name}", ROOT / f"{mod_name}.py"
        )
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules[f"think_guard_pkg.{mod_name}"] = mod
        spec.loader.exec_module(mod)
    return pkg


_load_pkg()
from think_guard_pkg.config_reader import parse_settings  # noqa: E402
from think_guard_pkg.sanitizer import (  # noqa: E402
    rescue_text_from_reasoning,
    sanitize_text_output,
)


class TestSanitizer(unittest.TestCase):
    def test_rescue_after_good(self):
        settings = parse_settings({})
        res = rescue_text_from_reasoning(
            "He shared name.\n\nGood, don't over-praise.陈建鑫，这名字挺稳\n\n&&reply&&",
            settings,
        )
        self.assertTrue(res.changed)
        self.assertEqual(res.completion_text, "陈建鑫，这名字挺稳\n\n&&reply&&")
        self.assertEqual(res.reasoning_content, "He shared name.\n\nGood, don't over-praise.")

    def test_rescue_disabled(self):
        settings = parse_settings({"enable_reasoning_rescue": False})
        res = rescue_text_from_reasoning("Draft.\n\nGood.正文内容", settings)
        self.assertFalse(res.changed)

    def test_custom_rescue_regex(self):
        settings = parse_settings(
            {"custom_rescue_regex": r"^(.*FINAL_ANSWER:)\s*(.+)$"}
        )
        res = rescue_text_from_reasoning("step 1\nFINAL_ANSWER: 你好世界", settings)
        self.assertTrue(res.changed)
        self.assertEqual(res.completion_text, "你好世界")
        self.assertEqual(res.reasoning_content, "step 1\nFINAL_ANSWER:")

    def test_strip_literal_think_tags(self):
        settings = parse_settings({})
        res = sanitize_text_output(
            "<think>internal draft</think>\n真正要发的回复", None, settings
        )
        self.assertTrue(res.changed)
        self.assertEqual(res.completion_text, "真正要发的回复")

    def test_strip_orphan_close_think_tag(self):
        settings = parse_settings({})
        res = sanitize_text_output(
            "internal draft without opening</thinking>\n真正回复", None, settings
        )
        self.assertTrue(res.changed)
        self.assertEqual(res.completion_text, "真正回复")

    def test_strip_draft_before_good(self):
        settings = parse_settings({})
        res = sanitize_text_output(
            "这套东西听着挺好玩, 不过先攒钱.\n\nGood.这套东西听着挺好玩，不过得先把钱攒出来\n\n&&reply&&",
            "",
            settings,
        )
        self.assertTrue(res.changed)
        self.assertEqual(res.completion_text, "这套东西听着挺好玩，不过得先把钱攒出来\n\n&&reply&&")
        self.assertIn("不过先攒钱.", res.reasoning_content or "")

    def test_truncate_degeneration_with_tag(self):
        settings = parse_settings({})
        res = sanitize_text_output(
            "理解，被坑过的人都会这么想\n\n&&happy&&\n\nGood.重复\n\nOne.重复\n\nOutput.重复",
            "",
            settings,
        )
        self.assertTrue(res.changed)
        self.assertEqual(res.completion_text, "理解，被坑过的人都会这么想\n\n&&happy&&")

    def test_truncate_degeneration_without_tag(self):
        settings = parse_settings({})
        res = sanitize_text_output(
            "正常第一句回复\n\nGood.第二句复读\n\nOne.第三句复读\n\nOutput.第四句复读",
            "",
            settings,
        )
        self.assertTrue(res.changed)
        self.assertEqual(res.completion_text, "正常第一句回复")

    def test_custom_strip_regexes(self):
        settings = parse_settings({"custom_strip_regexes": [r"\[INTERNAL:.*?\]"]})
        res = sanitize_text_output("[INTERNAL: debug] 你好", "", settings)
        self.assertTrue(res.changed)
        self.assertEqual(res.completion_text, "你好")

    def test_clean_reply_untouched(self):
        settings = parse_settings({})
        res = sanitize_text_output("今天天气不错，早点出门", "thought", settings)
        self.assertFalse(res.changed)
        self.assertEqual(res.completion_text, "今天天气不错，早点出门")


if __name__ == "__main__":
    unittest.main()
