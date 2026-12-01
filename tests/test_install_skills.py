"""Offline unit tests for scripts/install_skills.py and cross-agent discovery files."""
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import install_skills  # noqa: E402


class TestInstallSkills(unittest.TestCase):
    def test_discover_skills_finds_repo_skills(self):
        skills = install_skills.discover_skills()
        self.assertIn("proteus-skills", skills)
        self.assertIn("hermes-orchestrator", skills)

    def test_resolve_target_dirs_global_and_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            fake_proj = Path(tmp) / "proj"

            self.assertEqual(
                install_skills.resolve_target_dir("antigravity", home=fake_home),
                fake_home.resolve() / ".gemini" / "config" / "skills",
            )
            self.assertEqual(
                install_skills.resolve_target_dir("claude", home=fake_home),
                fake_home.resolve() / ".claude" / "skills",
            )
            self.assertEqual(
                install_skills.resolve_target_dir("codex", home=fake_home),
                fake_home.resolve() / ".codex" / "skills",
            )
            self.assertEqual(
                install_skills.resolve_target_dir("agents", home=fake_home),
                fake_home.resolve() / ".agents" / "skills",
            )
            self.assertEqual(
                install_skills.resolve_target_dir("claude", project=fake_proj),
                fake_proj.resolve() / ".claude" / "skills",
            )
            self.assertEqual(
                install_skills.resolve_target_dir("codex", project=fake_proj),
                fake_proj.resolve() / ".agents" / "skills",
            )

    def test_install_all_targets_without_bootstrap(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            res = install_skills.install_skills(
                targets=["all"],
                skills=["proteus-skills"],
                home=fake_home,
                bootstrap=False,
            )
            self.assertEqual(res["targets"], ["antigravity", "claude", "codex"])
            self.assertEqual(len(res["installed"]), 3)
            for item in res["installed"]:
                dest = Path(item["path"])
                self.assertTrue((dest / "SKILL.md").is_file())
                self.assertFalse((dest / ".venv-proteus").exists())

    def test_unknown_skill_raises_value_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                install_skills.install_skills(
                    targets=["claude"],
                    skills=["does-not-exist"],
                    home=Path(tmp),
                    bootstrap=False,
                )

    def test_cross_agent_discovery_and_no_computer_use_guardrails(self):
        claude_md = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn("skills/proteus-skills/SKILL.md", claude_md)
        self.assertIn("install_skills.py", claude_md)

        proteus_skill = (REPO_ROOT / "skills" / "proteus-skills" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("Do NOT Use Computer Use", proteus_skill)
        self.assertIn("native Windows shell", proteus_skill)


if __name__ == "__main__":
    unittest.main()
