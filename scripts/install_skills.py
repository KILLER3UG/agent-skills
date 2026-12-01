"""Install skills from this repository for Antigravity, Claude Code, Codex, and Hermes.

Copies selected skills into the target agent's global or project skills directory,
excludes transient caches (.venv-proteus, __pycache__), and optionally bootstraps
proteus-skills on Windows via scripts/setup_proteus9.py.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


REPO_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = REPO_ROOT / "skills"
ALL_TARGETS = ("antigravity", "claude", "codex")


def discover_skills(skills_dir: Path = SKILLS_DIR) -> list[str]:
    if not skills_dir.is_dir():
        return []
    return sorted(
        p.name
        for p in skills_dir.iterdir()
        if p.is_dir() and (p / "SKILL.md").is_file()
    )


def resolve_target_dir(
    target: str,
    *,
    home: Path | None = None,
    project: Path | None = None,
    platform: str | None = None,
) -> Path:
    plat = platform or sys.platform
    if project is not None:
        proj = Path(project).resolve()
        mapping = {
            "antigravity": proj / ".agents" / "skills",
            "agents": proj / ".agents" / "skills",
            "codex": proj / ".agents" / "skills",
            "claude": proj / ".claude" / "skills",
            "hermes": proj / ".hermes" / "skills",
        }
        if target not in mapping:
            raise ValueError(f"Unsupported target: {target}")
        return mapping[target]

    base_home = Path(home).resolve() if home is not None else Path.home()
    if target == "antigravity":
        return base_home / ".gemini" / "config" / "skills"
    if target == "claude":
        return base_home / ".claude" / "skills"
    if target == "codex":
        return base_home / ".codex" / "skills"
    if target == "agents":
        return base_home / ".agents" / "skills"
    if target == "hermes":
        if plat == "win32":
            local_app = os.environ.get("LOCALAPPDATA")
            if local_app and home is None:
                return Path(local_app) / "hermes" / "skills"
            return base_home / "AppData" / "Local" / "hermes" / "skills"
        return base_home / ".hermes" / "skills"
    raise ValueError(f"Unsupported target: {target}")


def copy_skill(skill_src: Path, target_dir: Path) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    dest = target_dir / skill_src.name
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(
        skill_src,
        dest,
        ignore=shutil.ignore_patterns(".venv-proteus", "__pycache__", "*.pyc"),
    )
    return dest


def bootstrap_proteus(skill_dest: Path, python_exe: str | None = None) -> dict:
    script = skill_dest / "scripts" / "setup_proteus9.py"
    if not script.is_file():
        return {"status": "skipped", "reason": "setup_proteus9.py not found"}
    exe = python_exe or sys.executable
    out = subprocess.check_output([exe, str(script)], text=True)
    return json.loads(out)


def install_skills(
    *,
    targets: list[str],
    skills: list[str] | None = None,
    home: Path | None = None,
    project: Path | None = None,
    bootstrap: bool = False,
    skills_dir: Path = SKILLS_DIR,
    platform: str | None = None,
) -> dict:
    available = discover_skills(skills_dir)
    selected = available if not skills else list(skills)
    unknown = [s for s in selected if s not in available]
    if unknown:
        raise ValueError(f"Unknown skill(s): {', '.join(unknown)}. Available: {', '.join(available)}")

    expanded_targets: list[str] = []
    for t in targets:
        if t == "all":
            for item in ALL_TARGETS:
                if item not in expanded_targets:
                    expanded_targets.append(item)
        elif t not in expanded_targets:
            expanded_targets.append(t)

    installed = []
    seen_dirs: set[Path] = set()
    for target in expanded_targets:
        target_dir = resolve_target_dir(target, home=home, project=project, platform=platform)
        if target_dir in seen_dirs:
            continue
        seen_dirs.add(target_dir)
        for skill_name in selected:
            dest = copy_skill(skills_dir / skill_name, target_dir)
            entry = {
                "target": target,
                "skill": skill_name,
                "path": str(dest),
            }
            if bootstrap and skill_name == "proteus-skills" and (platform or sys.platform) == "win32":
                entry["bootstrap"] = bootstrap_proteus(dest)
            installed.append(entry)

    return {"installed": installed, "skills": selected, "targets": expanded_targets}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target",
        action="append",
        choices=("antigravity", "claude", "codex", "agents", "hermes", "all"),
        help="Agent target to install for (repeatable; default: all = antigravity, claude, codex).",
    )
    parser.add_argument(
        "--skill",
        action="append",
        help="Specific skill name(s) to install (repeatable; default: all skills in skills/).",
    )
    parser.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Install into project-scoped skill folders under this directory instead of global home paths.",
    )
    parser.add_argument(
        "--home",
        type=Path,
        default=None,
        help="Override the user home directory for global installs.",
    )
    parser.add_argument(
        "--no-bootstrap",
        action="store_true",
        help="Skip running proteus-skills/scripts/setup_proteus9.py on Windows.",
    )
    args = parser.parse_args(argv)
    targets = args.target or ["all"]
    result = install_skills(
        targets=targets,
        skills=args.skill,
        home=args.home,
        project=args.project,
        bootstrap=not args.no_bootstrap,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
