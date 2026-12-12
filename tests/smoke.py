"""Real vendor installation into a new temporary workspace."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

cli = Path(__file__).resolve().parents[1] / "scripts/devenv.py"
tool = sys.argv[1]
versions = {"node": "22", "java": "21", "dotnet": "8", "python": "3.12"}
with tempfile.TemporaryDirectory(prefix="dem-smoke-") as d:
    root = Path(d)
    env = {**os.environ, "DEVENV_HOME": str(root / "settings"), "PYTHONUTF8": "1"}

    def call(*args):
        return json.loads(
            subprocess.check_output([sys.executable, "-B", str(cli), *args, "--json"], env=env, cwd=d)
        )

    call("init", "--apply")
    result = call("install", tool, versions.get(tool, "latest"), "--apply", "--verbose")
    print(result, flush=True)
    row = call("list")["tools"][0]
    assert (Path(row["path"]) / row["exe"]).is_file()
    assert call("doctor")["selected"][tool]["version"] == row["version"]
    if tool == "android":
        flags = ["android", row["version"], "--component", "platform-tools"]
        assert call("install", *flags)["licenses"]["status"] == "license_required"
        blocked = subprocess.run(
            [sys.executable, "-B", str(cli), "install", *flags, "--apply", "--json"],
            cwd=d,
            env=env,
            capture_output=True,
        )
        assert blocked.returncode == 3 and json.loads(blocked.stdout)["pending"], blocked
        assert not (Path(row["path"]).parents[1] / "platform-tools").exists()
    if tool in ("node", "python", "rust"):
        file = root / "bundle.zip"
        call("export", "--output", str(file), "--bundle", "--apply")
        other = root / "new"
        other.mkdir()
        call("init", "--workspace", str(other), "--apply")
        call("restore", str(file), "--workspace", str(other), "--offline", "--trusted-bundle", "--apply")
        assert call("list", "--workspace", str(other))["tools"][0]["version"] == row["version"]
    call("rollback", result["id"], "--apply")
    assert not call("list")["tools"]
