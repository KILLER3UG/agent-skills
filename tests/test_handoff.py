"""Offline unit tests for skills/handoff/scripts (no network, temp dirs only)."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "skills" / "handoff" / "scripts"))

import handoff_check  # noqa: E402
import install_hooks  # noqa: E402
import usage_statusline  # noqa: E402


def _status(five=None, week=None):
    rl = {}
    if five is not None:
        rl["five_hour"] = {"used_percentage": five, "resets_at": 1796416200}
    if week is not None:
        rl["seven_day"] = {"used_percentage": week, "resets_at": 1796551200}
    return {"model": {"display_name": "M"}, "rate_limits": rl}


class TestHandoff(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["HANDOFF_STATE_DIR"] = self.tmp.name
        for k in ("HANDOFF_THRESHOLD", "HANDOFF_WEEKLY_THRESHOLD"):
            os.environ.pop(k, None)

    def tearDown(self):
        os.environ.pop("HANDOFF_STATE_DIR", None)
        self.tmp.cleanup()

    def _record(self, five=None, week=None, age_ms=0):
        usage = usage_statusline.parse(_status(five, week))
        state = {**usage, "updated": int(time.time() * 1000) - age_ms}
        (Path(self.tmp.name) / "usage-state.json").write_text(json.dumps(state))

    def test_statusline_render(self):
        data = _status(96, 40)
        line = usage_statusline.render(data, usage_statusline.parse(data))
        self.assertIn("5h: 96% ⚠", line)
        self.assertIn("wk: 40%", line)
        self.assertIn("HANDOFF", line)

    def test_below_thresholds_no_fire(self):
        self._record(94, 97)
        self.assertIsNone(handoff_check.check({"session_id": "s"}))

    def test_five_hour_fires_once(self):
        self._record(95, 10)
        out = handoff_check.check({"session_id": "s", "hook_event_name": "UserPromptSubmit"})
        self.assertIn("5-hour usage at 95%", out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
        self.assertIsNone(handoff_check.check({"session_id": "s"}))

    def test_weekly_fires_then_five_hour_still_fires(self):
        self._record(40, 98)
        out = handoff_check.check({"session_id": "s"})
        self.assertIn("weekly usage at 98%", out["hookSpecificOutput"]["additionalContext"])
        self._record(96, 98)
        out = handoff_check.check({"session_id": "s"})
        msg = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("5-hour", msg)
        self.assertNotIn("weekly", msg)

    def test_stale_reading_ignored(self):
        self._record(99, 99, age_ms=handoff_check.STALE_MS + 1000)
        self.assertIsNone(handoff_check.check({"session_id": "s"}))

    def test_install_merge_and_uninstall(self):
        settings = {"hooks": {"PostToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "other"}]}]}}
        merged, notes = install_hooks.merge(json.loads(json.dumps(settings)), python="python")
        merged, _ = install_hooks.merge(merged, python="python")  # idempotent
        self.assertEqual(len(merged["hooks"]["PostToolUse"]), 2)
        self.assertEqual(len(merged["hooks"]["UserPromptSubmit"]), 1)
        self.assertIn("usage_statusline.py", merged["statusLine"]["command"])
        self.assertEqual(notes, [])
        self.assertEqual(install_hooks.unmerge(merged), settings)

    def test_install_keeps_existing_statusline(self):
        merged, notes = install_hooks.merge({"statusLine": {"type": "command", "command": "mine"}}, python="python")
        self.assertEqual(merged["statusLine"]["command"], "mine")
        self.assertTrue(notes)


if __name__ == "__main__":
    unittest.main()
