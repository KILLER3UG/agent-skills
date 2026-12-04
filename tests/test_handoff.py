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

    def _transcript(self, *contexts, sidechain_big=False, ts="2000-01-01T00:00:00Z"):
        path = Path(self.tmp.name) / "t.jsonl"
        lines = [json.dumps({"type": "user", "message": {"content": "hi"}})]
        for c in contexts:
            lines.append(json.dumps({"type": "assistant", "timestamp": ts, "message": {"usage": {
                "input_tokens": 2, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": c - 1002}}}))
        if sidechain_big:
            lines.append(json.dumps({"isSidechain": True, "message": {"usage": {"input_tokens": 999999}}}))
        path.write_text("\n".join(lines) + "\n")
        return str(path)

    def test_context_tokens_measured_and_sidechain_ignored(self):
        t = self._transcript(30_000, 80_000, 150_000, sidechain_big=True)
        self.assertEqual(handoff_check.context_tokens(t), (30_000, 150_000))

    def test_context_small_no_fire(self):
        t = self._transcript(30_000, 90_000)
        self.assertIsNone(handoff_check.check({"session_id": "c", "transcript_path": t}))

    def test_context_not_worth_switching_with_heavy_baseline(self):
        t = self._transcript(75_000, 140_000)  # new session ~78k: under 2x cheaper
        self.assertIsNone(handoff_check.check({"session_id": "h", "transcript_path": t}))
        t = self._transcript(75_000, 160_000)
        self.assertIsNotNone(handoff_check.check({"session_id": "h", "transcript_path": t}))

    def test_context_crossing_fires_with_numbers_then_every_step(self):
        t = self._transcript(30_000, 120_000)
        out = handoff_check.check({"session_id": "c", "transcript_path": t})
        msg = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("~120k", msg)
        self.assertIn("~30k", msg)
        self.assertIn("NEW session", msg)
        self.assertIsNone(handoff_check.check({"session_id": "c", "transcript_path": t}))
        t = self._transcript(30_000, 160_000)
        self.assertIsNotNone(handoff_check.check({"session_id": "c", "transcript_path": t}))

    def test_context_fires_on_resume_even_if_already_reminded(self):
        t = self._transcript(30_000, 120_000)
        handoff_check.check({"session_id": "r", "transcript_path": t})
        out = handoff_check.check({"session_id": "r", "transcript_path": t,
                                   "hook_event_name": "SessionStart", "source": "resume"})
        self.assertIn("resumed", out["hookSpecificOutput"]["additionalContext"])

    def test_context_fires_after_idle_gap(self):
        t = self._transcript(30_000, 120_000)
        now = int(time.time() * 1000)
        ev = {"session_id": "i", "transcript_path": t, "hook_event_name": "UserPromptSubmit"}
        self.assertIsNotNone(handoff_check.check(ev, now_ms=now))
        self.assertIsNone(handoff_check.check(ev, now_ms=now + 5 * 60_000))
        out = handoff_check.check(ev, now_ms=now + 3 * 3600_000)
        self.assertIn("came back", out["hookSpecificOutput"]["additionalContext"])

    def test_scan_reports_cache_hit_rate(self):
        m = handoff_check.scan_transcript(self._transcript(30_000, 120_000))
        self.assertGreater(m["hit_rate"], 0.95)

    def test_warm_cache_message_gives_breakeven(self):
        now = int(time.time() * 1000)
        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now / 1000 - 30))
        t = self._transcript(30_000, 120_000, ts=ts)
        out = handoff_check.check({"session_id": "w", "transcript_path": t}, now_ms=now)
        msg = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("cache hit rate", msg)
        self.assertIn("pays off after", msg)
        self.assertNotIn("expired", msg)

    def test_cold_cache_message_after_gap(self):
        t = self._transcript(30_000, 120_000)  # last turn long ago
        out = handoff_check.check({"session_id": "k", "transcript_path": t,
                                   "hook_event_name": "SessionStart", "source": "resume"})
        msg = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("expired", msg)
        self.assertIn("cheaper immediately", msg)

    def test_reminder_lists_existing_handoffs_with_owner(self):
        cwd = Path(self.tmp.name) / "proj"
        cwd.mkdir()
        (cwd / "HANDOFF.md").write_text("# Handoff - other task\n_Session: someone-else_\n")
        (cwd / "HANDOFF-mine.md").write_text("# Handoff - mine\n_Session: me-123_\n")
        self._record(96, 10)
        out = handoff_check.check({"session_id": "me-123", "cwd": str(cwd)})
        msg = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Session id for the note's 'Session:' line: me-123", msg)
        self.assertIn("HANDOFF.md (Handoff - other task; another session or unknown: do NOT overwrite)", msg)
        self.assertIn("HANDOFF-mine.md (Handoff - mine; THIS session's note", msg)

    def _write(self, name, records):
        path = Path(self.tmp.name) / name
        path.write_text("\n".join(json.dumps(r) for r in records) + "\n")
        return str(path)

    def test_codex_rollout_context_and_rate_limits(self):
        def tc(inp, cached, five=10.0, week=10.0):
            return {"timestamp": "2000-01-01T00:00:00Z", "type": "event_msg", "payload": {
                "type": "token_count",
                "info": {"last_token_usage": {"input_tokens": inp, "cached_input_tokens": cached}},
                "rate_limits": {"primary": {"used_percent": five, "window_minutes": 300, "resets_at": 1796416200},
                                "secondary": {"used_percent": week, "window_minutes": 10080, "resets_at": 1796551200}}}}
        t = self._write("rollout.jsonl", [{"type": "session_meta", "payload": {}}, tc(20_000, 0), tc(120_000, 118_000, five=96)])
        m = handoff_check.scan_transcript(t)
        self.assertEqual((m["harness"], m["start"], m["current"]), ("codex", 20_000, 120_000))
        out = handoff_check.check({"session_id": "cx", "transcript_path": t,
                                   "hook_event_name": "UserPromptSubmit"})
        msg = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("5-hour usage at 96%", msg)
        self.assertIn("~120k", msg)

    def test_gemini_chat_record_and_event_alias(self):
        rec = lambda inp, cached: {"type": "gemini", "timestamp": "2000-01-01T00:00:00Z",
                                   "tokens": {"input": inp, "cached": cached, "output": 50}}
        t = self._write("chat.jsonl", [{"type": "user", "content": "hi"}, rec(15_000, 0), rec(110_000, 100_000)])
        m = handoff_check.scan_transcript(t)
        self.assertEqual((m["harness"], m["start"], m["current"]), ("gemini", 15_000, 110_000))
        now = int(time.time() * 1000)
        ev = {"session_id": "g", "transcript_path": t, "hook_event_name": "BeforeAgent"}
        handoff_check.check(ev, now_ms=now)
        out = handoff_check.check(ev, now_ms=now + 2 * 3600_000)  # BeforeAgent acts like UserPromptSubmit
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "BeforeAgent")
        self.assertIn("came back", out["hookSpecificOutput"]["additionalContext"])

    def test_install_codex_and_gemini_targets(self):
        cx, _ = install_hooks.merge({}, python="python", target="codex")
        self.assertEqual(sorted(cx["hooks"]), ["PostToolUse", "SessionStart", "UserPromptSubmit"])
        self.assertNotIn("statusLine", cx)
        gm, _ = install_hooks.merge({"ui": {"theme": "x"}}, python="python", target="gemini")
        self.assertEqual(sorted(gm["hooks"]), ["AfterTool", "BeforeAgent", "SessionStart"])
        self.assertEqual(gm["hooks"]["BeforeAgent"][0]["hooks"][0]["timeout"], 10000)
        self.assertEqual(install_hooks.unmerge(gm), {"ui": {"theme": "x"}, "hooks": {}})

    def test_install_merge_and_uninstall(self):
        settings = {"hooks": {"PostToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "other"}]}]}}
        merged, notes = install_hooks.merge(json.loads(json.dumps(settings)), python="python")
        merged, _ = install_hooks.merge(merged, python="python")  # idempotent
        self.assertEqual(len(merged["hooks"]["PostToolUse"]), 2)
        self.assertEqual(len(merged["hooks"]["UserPromptSubmit"]), 1)
        self.assertEqual(len(merged["hooks"]["SessionStart"]), 1)
        self.assertIn("usage_statusline.py", merged["statusLine"]["command"])
        self.assertEqual(notes, [])
        self.assertEqual(install_hooks.unmerge(merged), settings)

    def test_install_keeps_existing_statusline(self):
        merged, notes = install_hooks.merge({"statusLine": {"type": "command", "command": "mine"}}, python="python")
        self.assertEqual(merged["statusLine"]["command"], "mine")
        self.assertTrue(notes)


if __name__ == "__main__":
    unittest.main()
