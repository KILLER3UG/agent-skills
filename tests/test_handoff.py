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


def _status(five=None, week=None, ctx=None, sid=None):
    rl = {}
    if five is not None:
        rl["five_hour"] = {"used_percentage": five, "resets_at": 1796416200}
    if week is not None:
        rl["seven_day"] = {"used_percentage": week, "resets_at": 1796551200}
    data = {"model": {"display_name": "M"}, "rate_limits": rl}
    if ctx is not None:
        data["context_window"] = {"used_percentage": ctx}
    if sid is not None:
        data["session_id"] = sid
    return data


class TestHandoff(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["HANDOFF_STATE_DIR"] = self.tmp.name
        for k in ("HANDOFF_THRESHOLD", "HANDOFF_WEEKLY_THRESHOLD", "HANDOFF_STATE_KEEP_DAYS",
                  "HANDOFF_CONTEXT_WINDOW", "HANDOFF_CONTEXT_PCT"):
            os.environ.pop(k, None)
        # Most tests check the other triggers; the usage poll has its own tests below.
        os.environ["HANDOFF_USAGE_POLL_MINUTES"] = "0"

    def tearDown(self):
        os.environ.pop("HANDOFF_STATE_DIR", None)
        os.environ.pop("HANDOFF_USAGE_POLL_MINUTES", None)
        self.tmp.cleanup()

    def _ctx(self, out):
        return out["hookSpecificOutput"]["additionalContext"] if out else None

    def test_usage_poll_when_claude_has_no_statusline(self):
        os.environ["HANDOFF_USAGE_POLL_MINUTES"] = "20"
        t = self._transcript(30_000, 40_000)
        now = int(time.time() * 1000)
        ev = {"session_id": "d", "transcript_path": t, "hook_event_name": "UserPromptSubmit"}
        msg = self._ctx(handoff_check.check(ev, now_ms=now))
        self.assertIn("mcp__ccd_session_mgmt__get_usage", msg)
        self.assertIn("5-hour window is at or above 98%", msg)
        self.assertIn("weekly window at or above 97%", msg)
        self.assertNotIn("context.percentUsed", msg)  # context trigger is off by default
        self.assertIn("Session id for a note's 'Session:' line: d", msg)
        self.assertIsNone(handoff_check.check(ev, now_ms=now + 19 * 60_000))
        self.assertIsNotNone(handoff_check.check(ev, now_ms=now + 21 * 60_000))
        os.environ["HANDOFF_CONTEXT_PCT"] = "90"
        msg = self._ctx(handoff_check.check(ev, now_ms=now + 42 * 60_000))
        self.assertIn("context.percentUsed at or above 90%", msg)

    def test_usage_poll_uses_custom_thresholds(self):
        os.environ["HANDOFF_USAGE_POLL_MINUTES"] = "20"
        os.environ["HANDOFF_THRESHOLD"] = "90"
        msg = self._ctx(handoff_check.check({"session_id": "d2"}))
        self.assertIn("at or above 90%", msg)

    def test_usage_poll_silent_with_fresh_statusline(self):
        os.environ["HANDOFF_USAGE_POLL_MINUTES"] = "20"
        self._record(50, 50)
        self.assertIsNone(handoff_check.check({"session_id": "f"}))

    def test_usage_poll_after_statusline_goes_stale(self):
        os.environ["HANDOFF_USAGE_POLL_MINUTES"] = "20"
        self._record(99, 99, age_ms=handoff_check.STALE_MS + 1000)
        msg = self._ctx(handoff_check.check({"session_id": "st"}))
        self.assertIn("get_usage", msg)
        self.assertNotIn("usage at 99%", msg)

    def test_usage_poll_off_by_default_in_tests_and_when_zero(self):
        self.assertIsNone(handoff_check.check({"session_id": "z"}))

    def test_usage_poll_not_for_codex_or_gemini(self):
        os.environ["HANDOFF_USAGE_POLL_MINUTES"] = "20"
        g = self._write("chat.jsonl", [{"type": "gemini", "timestamp": "2000-01-01T00:00:00Z",
                                        "tokens": {"input": 1000, "cached": 0}}])
        self.assertIsNone(handoff_check.check({"session_id": "g", "transcript_path": g}))
        self.assertIsNone(handoff_check.check({"session_id": "g2", "hook_event_name": "BeforeAgent"}))
        cx = str(Path(self.tmp.name) / ".codex" / "sessions" / "none.jsonl")
        self.assertIsNone(handoff_check.check({"session_id": "c", "transcript_path": cx}))

    def test_usage_poll_yields_to_real_trigger(self):
        os.environ["HANDOFF_USAGE_POLL_MINUTES"] = "20"
        t = self._transcript(30_000, 120_000)
        msg = self._ctx(handoff_check.check({"session_id": "y", "transcript_path": t,
                                             "hook_event_name": "SessionStart", "source": "resume"}))
        self.assertIn("~120k", msg)
        self.assertNotIn("get_usage", msg)

    def test_state_prunes_old_sessions(self):
        now = int(time.time() * 1000)
        day = 86_400_000
        state_file = Path(self.tmp.name) / "handoff-state.json"
        state_file.write_text(json.dumps({
            "old": {"touched": now - 15 * day, "seen": {}},
            "recent": {"touched": now - 3 * day, "seen": {}},
            "legacy": {"seen": {"5h|1": True}},
            "junk": 5,
        }))
        handoff_check.check({"session_id": "new"}, now_ms=now)
        state = json.loads(state_file.read_text())
        self.assertEqual(sorted(state), ["legacy", "new", "recent"])
        self.assertEqual(state["legacy"]["touched"], now)  # clock starts now for old-format entries
        handoff_check.check({"session_id": "new"}, now_ms=now + 15 * day)
        self.assertEqual(sorted(json.loads(state_file.read_text())), ["new"])

    def _record(self, five=None, week=None, age_ms=0, ctx=None, sid=None):
        usage = usage_statusline.parse(_status(five, week, ctx, sid))
        state = {**usage, "updated": int(time.time() * 1000) - age_ms}
        (Path(self.tmp.name) / "usage-state.json").write_text(json.dumps(state))

    def test_statusline_render(self):
        data = _status(98, 40)
        line = usage_statusline.render(data, usage_statusline.parse(data))
        self.assertIn("5h: 98% ⚠", line)
        self.assertIn("wk: 40%", line)
        self.assertIn("HANDOFF", line)

    def test_below_thresholds_no_fire(self):
        self._record(97, 96)
        self.assertIsNone(handoff_check.check({"session_id": "s"}))

    def test_five_hour_fires_once(self):
        self._record(98, 10)
        out = handoff_check.check({"session_id": "s", "hook_event_name": "UserPromptSubmit"})
        self.assertIn("5-hour usage at 98%", out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
        self.assertIsNone(handoff_check.check({"session_id": "s"}))

    def test_weekly_fires_then_five_hour_still_fires(self):
        self._record(40, 97)
        out = handoff_check.check({"session_id": "s"})
        self.assertIn("weekly usage at 97%", out["hookSpecificOutput"]["additionalContext"])
        self._record(99, 97)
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

    def test_resume_not_worth_switching_with_heavy_baseline(self):
        resume = {"hook_event_name": "SessionStart", "source": "resume"}
        t = self._transcript(75_000, 140_000)  # new session ~78k: under 2x cheaper
        self.assertIsNone(handoff_check.check({"session_id": "h", "transcript_path": t, **resume}))
        t = self._transcript(75_000, 160_000)
        self.assertIsNotNone(handoff_check.check({"session_id": "h", "transcript_path": t, **resume}))

    def test_working_session_not_interrupted_for_growing(self):
        for i, cur in enumerate((120_000, 160_000, 250_000, 400_000)):
            t = self._transcript(30_000, cur)
            ev = {"session_id": "c", "transcript_path": t,
                  "hook_event_name": "PostToolUse" if i % 2 else "UserPromptSubmit"}
            self.assertIsNone(handoff_check.check(ev))
        startup = {"session_id": "n", "transcript_path": t, "hook_event_name": "SessionStart", "source": "startup"}
        self.assertIsNone(handoff_check.check(startup))

    def test_full_context_window_is_silent_by_default(self):
        os.environ["HANDOFF_CONTEXT_WINDOW"] = "125000"
        t = self._transcript(30_000, 120_000)  # 96%
        self.assertIsNone(handoff_check.check({"session_id": "q", "transcript_path": t}))
        self._record(10, 10, ctx=96, sid="q2")
        self.assertIsNone(handoff_check.check({"session_id": "q2", "transcript_path": t}))

    def test_context_window_nearly_full_fires_once_with_numbers(self):
        os.environ["HANDOFF_CONTEXT_PCT"] = "90"
        os.environ["HANDOFF_CONTEXT_WINDOW"] = "200000"
        t = self._transcript(30_000, 170_000)  # 85%
        self.assertIsNone(handoff_check.check({"session_id": "c", "transcript_path": t}))
        t = self._transcript(30_000, 180_000)  # 90%
        msg = self._ctx(handoff_check.check({"session_id": "c", "transcript_path": t}))
        self.assertIn("90% full", msg)
        self.assertIn("~180k", msg)
        self.assertIn("~30k", msg)
        self.assertIn("NEW session", msg)
        self.assertIsNone(handoff_check.check({"session_id": "c", "transcript_path": t}))

    def test_context_pct_from_statusline_only_for_same_session(self):
        os.environ["HANDOFF_CONTEXT_PCT"] = "90"
        t = self._transcript(30_000, 60_000)
        self._record(10, 10, ctx=96, sid="other")
        self.assertIsNone(handoff_check.check({"session_id": "me", "transcript_path": t}))
        self._record(10, 10, ctx=96, sid="me")
        self.assertIn("96% full", self._ctx(handoff_check.check({"session_id": "me", "transcript_path": t})))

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
        self.assertIsNone(handoff_check.check(ev, now_ms=now))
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
        os.environ["HANDOFF_CONTEXT_PCT"] = "90"
        os.environ["HANDOFF_CONTEXT_WINDOW"] = "125000"  # 96% full while working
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
        self._record(99, 10)
        out = handoff_check.check({"session_id": "me-123", "cwd": str(cwd)})
        msg = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Session id for the note's 'Session:' line: me-123", msg)
        self.assertIn("HANDOFF.md (Handoff - other task; another session or unknown: do NOT overwrite)", msg)
        self.assertIn("HANDOFF-mine.md (Handoff - mine; THIS session's note", msg)

    def test_resume_with_own_note_points_to_it(self):
        cwd = Path(self.tmp.name) / "proj2"
        cwd.mkdir()
        (cwd / "HANDOFF-task.md").write_text("# Handoff - task\n_Session: me-9_\n")
        (cwd / "HANDOFF-other.md").write_text("# Handoff - other\n_Session: someone_\n")
        t = self._transcript(30_000, 120_000)
        msg = self._ctx(handoff_check.check({"session_id": "me-9", "cwd": str(cwd), "transcript_path": t,
                                             "hook_event_name": "SessionStart", "source": "resume"}))
        self.assertIn("This session already wrote HANDOFF-task.md", msg)
        self.assertIn(f"Read {cwd / 'HANDOFF-task.md'}, load its", msg)
        self.assertNotIn("already wrote HANDOFF-other.md", msg)
        # No note of its own: no reuse hint.
        msg = self._ctx(handoff_check.check({"session_id": "x-1", "cwd": str(cwd), "transcript_path": t,
                                             "hook_event_name": "SessionStart", "source": "resume"}))
        self.assertNotIn("already wrote", msg)

    def _notes_dir(self):
        cwd = Path(self.tmp.name) / "notes"
        cwd.mkdir()
        (cwd / "HANDOFF-done-mine.md").write_text(
            "# Handoff - done mine\n_Session: me-5_\n\n## Tasks\n<!-- [ ] not started -->\n"
            "- [x] first\n- [X] second\n\n## Next steps\n- [ ] not a task line\n")
        (cwd / "HANDOFF-done-other.md").write_text(
            "# Handoff - done other\n_Session: other_\n\n## Tasks\n- [x] all tasks done\n")
        (cwd / "HANDOFF-open.md").write_text(
            "# Handoff - open\n_Session: other_\n\n## Tasks\n- [x] a\n- [ ] b\n")
        (cwd / "HANDOFF-mid.md").write_text(
            "# Handoff - mid\n_Session: me-5_\n\n## Tasks\n- [x] a\n- [~] b\n")
        (cwd / "HANDOFF-empty.md").write_text("# Handoff - empty\n_Session: other_\n\n## Tasks\n")
        return cwd

    def test_finished_notes_flagged(self):
        cwd = self._notes_dir()
        found = {n: done for n, _, _, done in handoff_check.find_handoffs(str(cwd), "me-5")}
        self.assertEqual(found, {"HANDOFF-done-mine.md": True, "HANDOFF-done-other.md": True,
                                 "HANDOFF-open.md": False, "HANDOFF-mid.md": False,
                                 "HANDOFF-empty.md": False})

    def test_finished_note_wording_own_vs_other(self):
        cwd = self._notes_dir()
        desc = "; ".join(handoff_check.existing_handoffs(str(cwd), "me-5"))
        self.assertIn("HANDOFF-done-mine.md (Handoff - done mine; all tasks done; THIS session's note: "
                      "delete it (only that file) and tell the user)", desc)
        self.assertIn("HANDOFF-done-other.md (Handoff - done other; all tasks done; another session or "
                      "unknown: mention it to the user once and offer to delete it; don't delete it unasked)", desc)
        self.assertIn("HANDOFF-mid.md (Handoff - mid; THIS session's note: you may refresh it)", desc)
        self.assertIn("HANDOFF-open.md (Handoff - open; another session or unknown: do NOT overwrite)", desc)

    def test_startup_reminder_fires_once(self):
        cwd = self._notes_dir()
        ev = {"session_id": "me-5", "cwd": str(cwd), "hook_event_name": "SessionStart", "source": "startup"}
        msg = self._ctx(handoff_check.check(ev))
        self.assertIn("finished handoff notes (all tasks done)", msg)
        self.assertIn("HANDOFF-done-mine.md", msg)
        self.assertIn("HANDOFF-done-other.md", msg)
        self.assertNotIn("HANDOFF-open.md", msg)
        self.assertIsNone(handoff_check.check(ev))
        # Not on resume or other events.
        for extra in ({"source": "resume"}, {"hook_event_name": "UserPromptSubmit"}):
            self.assertIsNone(handoff_check.check({**ev, "session_id": "n-" + str(extra), **extra}))

    def test_startup_reminder_joins_usage_poll(self):
        os.environ["HANDOFF_USAGE_POLL_MINUTES"] = "20"
        cwd = self._notes_dir()
        msg = self._ctx(handoff_check.check({"session_id": "p", "cwd": str(cwd),
                                             "hook_event_name": "SessionStart", "source": "startup"}))
        self.assertIn("get_usage", msg)
        self.assertIn("finished handoff notes", msg)

    def test_no_startup_reminder_without_finished_notes(self):
        cwd = Path(self.tmp.name) / "open-only"
        cwd.mkdir()
        (cwd / "HANDOFF-x.md").write_text("# Handoff - x\n_Session: s_\n\n## Tasks\n- [ ] todo\n")
        self.assertIsNone(handoff_check.check({"session_id": "s", "cwd": str(cwd),
                                               "hook_event_name": "SessionStart", "source": "startup"}))

    def test_only_first_lines_of_note_read(self):
        cwd = Path(self.tmp.name) / "long"
        cwd.mkdir()
        filler = "\n".join("text" for _ in range(handoff_check.NOTE_MAX_LINES))
        (cwd / "HANDOFF-long.md").write_text(f"# Handoff - long\n{filler}\n## Tasks\n- [x] done\n")
        self.assertFalse(handoff_check.find_handoffs(str(cwd), "s")[0][3])

    def _write(self, name, records):
        path = Path(self.tmp.name) / name
        path.write_text("\n".join(json.dumps(r) for r in records) + "\n")
        return str(path)

    def test_codex_rollout_context_and_rate_limits(self):
        def tc(inp, cached, five=10.0, week=10.0):
            return {"timestamp": "2000-01-01T00:00:00Z", "type": "event_msg", "payload": {
                "type": "token_count",
                "info": {"last_token_usage": {"input_tokens": inp, "cached_input_tokens": cached},
                         "model_context_window": 125_000},
                "rate_limits": {"primary": {"used_percent": five, "window_minutes": 300, "resets_at": 1796416200},
                                "secondary": {"used_percent": week, "window_minutes": 10080, "resets_at": 1796551200}}}}
        os.environ["HANDOFF_CONTEXT_PCT"] = "90"
        t = self._write("rollout.jsonl", [{"type": "session_meta", "payload": {}}, tc(20_000, 0), tc(120_000, 118_000, five=99)])
        m = handoff_check.scan_transcript(t)
        self.assertEqual((m["harness"], m["start"], m["current"]), ("codex", 20_000, 120_000))
        out = handoff_check.check({"session_id": "cx", "transcript_path": t,
                                   "hook_event_name": "UserPromptSubmit"})
        msg = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("5-hour usage at 99%", msg)
        self.assertIn("96% full", msg)  # from Codex's model_context_window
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
