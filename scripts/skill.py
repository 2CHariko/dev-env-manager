"""Build and install the portable Skill. User data lives outside this tree."""

import argparse
import hashlib
import os
import shutil
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True
from dev_env_manager import __version__

ROOT = Path(__file__).resolve().parents[1]
NAME = "dev-env-manager"


def files():
    for name in ("SKILL.md", "LICENSE", "scripts", "references", "agents", "assets"):
        base = ROOT / name
        for p in sorted(base.rglob("*")) if base.is_dir() else [base]:
            if (
                p.is_file()
                and p.suffix in ("", ".py", ".md", ".toml", ".yaml", ".json")
                and "__pycache__" not in p.parts
            ):
                yield p.relative_to(ROOT)


def build():
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    out = dist / f"{NAME}-v{__version__}.zip"
    with zipfile.ZipFile(out, "w") as z:
        for f in files():
            entry = zipfile.ZipInfo(NAME + "/" + f.as_posix())
            z.writestr(entry, (ROOT / f).read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    checksum = hashlib.sha256(out.read_bytes()).hexdigest()
    (dist / "SHA256SUMS.txt").write_bytes(f"{checksum}  {out.name}\n".encode())
    print(out, checksum)


def main():
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["build", "install", "update", "uninstall", "status"])
    p.add_argument("--apply", action="store_true")
    p.add_argument(
        "--target",
        choices=["agents", "codex", "claude-code", "opencode", "gemini"],
        default="agents",
        help="Offline installation root. Prefer npx skills for multi-agent installs.",
    )
    p.add_argument("--skills-dir", type=Path, help="Explicit offline skills parent directory")
    args = p.parse_args()
    if args.action == "build":
        return build()
    user = Path.home()
    roots = {
        "agents": user / ".agents",
        "codex": Path(os.environ.get("CODEX_HOME", user / ".codex")),
        "claude-code": Path(os.environ.get("CLAUDE_CONFIG_DIR", user / ".claude")),
        "opencode": Path(os.environ.get("XDG_CONFIG_HOME", user / ".config")) / "opencode",
        "gemini": user / ".gemini",
    }
    parent = (args.skills_dir or roots[args.target] / "skills").absolute()
    home = parent.parent
    target = parent / NAME
    if os.path.lexists(target) and (target.lstat().st_file_attributes & 1024):
        raise SystemExit("Linked skill: manage the link manually")
    old = target / "scripts/dev_env_manager/__init__.py"
    print(
        "Target",
        target,
        "available",
        __version__,
        "installed",
        old.read_text().splitlines()[-1] if old.exists() else "none",
    )
    if not args.apply or args.action == "status":
        return
    lock = user / ".agents/.skill-lock.json"
    if target.exists() and lock.is_file():
        import json

        if (
            NAME in json.loads(lock.read_text(encoding="utf-8-sig")).get("skills", {})
            and parent == user / ".agents/skills"
        ):
            raise SystemExit("Managed by Skills CLI. Use npx skills update or remove.")
    if target.exists() and (not old.is_file() or args.action == "install"):
        raise SystemExit("Target exists. Check status before update.")
    if not target.exists() and args.action != "install":
        raise SystemExit("Not installed")
    target.parent.mkdir(parents=True, exist_ok=True)
    backup = home / "skill-backups" / (NAME + "-" + uuid.uuid4().hex)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / NAME
        if args.action != "uninstall":
            for f in files():
                (stage / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / f, stage / f)
        if target.exists():
            backup.parent.mkdir(parents=True, exist_ok=True)
            target.rename(backup)
            print("Backup", backup)
        try:
            if args.action != "uninstall":
                stage.rename(target)
        except OSError:
            if backup.exists():
                backup.rename(target)
            raise


if __name__ == "__main__":
    main()
