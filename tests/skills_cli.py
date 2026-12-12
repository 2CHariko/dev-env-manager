"""Install a clean snapshot using Vercel Skills CLI in a disposable Windows user profile."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "dev-env-manager"


def profile(base):
    home = base / "user"
    home.mkdir(parents=True, exist_ok=True)
    env = dict(
        os.environ,
        USERPROFILE=str(home),
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / ".config"),
        CODEX_HOME=str(home / ".codex"),
        CLAUDE_CONFIG_DIR=str(home / ".claude"),
        DEVENV_HOME=str(home / ".dev-env-manager"),
        DISABLE_TELEMETRY="1",
        NO_COLOR="1",
    )
    for key in ("OPENCODE_CONFIG_DIR", "AGENTS_HOME", "SKILLS_HOME"):
        env.pop(key, None)
    env["npm_config_cache"] = subprocess.check_output(
        ["npm.cmd", "config", "get", "cache"], text=True
    ).strip()
    detected = subprocess.check_output(
        ["node", "-p", "require('os').homedir()"], env=env, text=True
    ).strip()
    assert Path(detected) == home, detected
    return home, env


def check(base):
    home, env = profile(base)
    source = base / "source" / NAME
    project = base / "example"
    project.mkdir()
    files = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    for name in filter(None, files):
        (source / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, source / name)
    subprocess.run(
        [
            "npx.cmd",
            "--yes",
            "skills@1.10.1",
            "add",
            "./source/" + NAME,
            "-g",
            "-s",
            NAME,
            "-a",
            "codex",
            "claude-code",
            "opencode",
            "-y",
            "--json",
        ],
        env=env,
        cwd=base,
        check=True,
        timeout=150,
    )
    version = subprocess.check_output(
        [sys.executable, "-B", ROOT / "scripts/devenv.py", "--version"]
    ).strip()
    for folder in (".agents/skills", ".claude/skills"):
        target = home / folder / NAME
        assert (target / "SKILL.md").read_bytes() == (ROOT / "SKILL.md").read_bytes(), target
        cmd = [sys.executable, "-B", target / "scripts/devenv.py"]
        assert subprocess.check_output([*cmd, "--version"], cwd=project, env=env).strip() == version
        info = json.loads(
            subprocess.check_output(
                [*cmd, "doctor", "--workspace", project, "--json"], cwd=project, env=env
            )
        )
        assert not info["issues"]
        print(folder, version, "doctor OK")
    assert not (project / ".dev").exists()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder).resolve())
