import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dev_env_manager import android, config, detect, providers, storage
from dev_env_manager.cli import parse, run


class Workspace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "测试 code"
        self.root.mkdir()
        self.project = self.root / "demo"
        self.project.mkdir()
        home = patch.object(config, "HOME", self.root.parent / "user")
        home.start()
        self.addCleanup(home.stop)

    def cli(self, *args):
        return run(
            parse(["--workspace", str(self.root), "--project", str(self.project), *map(str, args)])
        )

    def init(self):
        self.cli("init", "--apply")

    def android_fixture(self):
        self.init()

        def mock_install(release, target, *_):
            (target / "bin").mkdir(parents=True)
            (target / "bin/sdkmanager.bat").touch()

        with (
            patch.object(providers, "install", side_effect=mock_install),
            patch.object(providers, "resolve", return_value={"tool": "android", "version": "24.0"}),
        ):
            self.cli("install", "android", "24.0", "--apply")
        xml = b"""<repository><license id="standard">Line  one
Line two
</license><remotePackage path="platform-tools"><uses-license ref="standard"/></remotePackage>
<remotePackage path="platform-tools"><channelRef ref="channel-1"/><uses-license ref="beta"/></remotePackage>
<remotePackage path="platforms;android-35"><uses-license ref="standard"/>
<dependencies><dependency path="platform-tools"/></dependencies></remotePackage></repository>"""
        mock = patch.object(providers, "get", side_effect=lambda *_: io.BytesIO(xml))
        mock.start()
        self.addCleanup(mock.stop)
        return self.root / ".dev/sdk/android/licenses/standard"

    def test_license_batch_resume(self):
        receipt = self.android_fixture()
        flags = ["android", "24.0", "--component", "platforms;android-35"]
        info = self.cli("licenses", *flags)
        self.assertEqual(
            info["pending"],
            [
                dict(
                    id="standard",
                    digest=android.fingerprint("Line one Line two"),
                    packages=["platforms;android-35", "platform-tools"],
                )
            ],
        )
        file = self.root / "saved.json"
        self.cli("install", *flags, "--save-plan", file)
        with patch.object(providers, "components") as install:
            self.assertEqual(self.cli("apply", file)["status"], "license_required")
            install.assert_not_called()
            self.assertFalse(receipt.exists())
            receipt.parent.mkdir()
            receipt.write_text(info["pending"][0]["digest"])
            self.assertEqual(self.cli("apply", file)["status"], "done")
            install.assert_called_once()

    def test_interactive_review(self):
        receipt = self.android_fixture()
        flags = [
            "install",
            "android",
            "24.0",
            "--component",
            "platform-tools",
            "--apply",
            "--review-licenses",
        ]
        with patch.object(sys.stdin, "isatty", return_value=False):
            with self.assertRaisesRegex(ValueError, "human-operated"):
                self.cli(*flags)
        with (
            patch.object(sys.stdin, "isatty", return_value=True),
            patch.object(sys.stdout, "isatty", return_value=True),
            patch.object(subprocess, "run") as review,
            patch.object(providers, "components") as install,
        ):
            self.assertEqual(self.cli(*flags)["status"], "license_required")
            install.assert_not_called()
            self.assertEqual(review.call_args.args[0][-1], "--licenses")
            self.assertNotIn("input", review.call_args.kwargs)

            def approve(*args, **kwargs):
                receipt.parent.mkdir()
                receipt.write_text(android.fingerprint("Line one Line two"))

            review.side_effect = approve
            self.assertEqual(self.cli(*flags)["status"], "done")
            install.assert_called_once()

    def test_unknown_packages_block(self):
        self.android_fixture()
        flags = ["install", "android", "24.0", "--component", "platforms;android-999", "--apply"]
        with patch.object(providers, "components") as install:
            self.assertEqual(self.cli(*flags)["status"], "unresolved")
            install.assert_not_called()
        with self.assertRaises(ValueError):
            self.cli(*flags, "--offline")
        with self.assertRaises(ValueError):
            self.cli(*flags, "--review-licenses", "--json")

    def tool(self):
        base = self.project / "kit"
        base.mkdir()
        shutil.copy2(os.environ["COMSPEC"], base / "demo.exe")
        return base

    def test_preview(self):
        self.assertTrue(self.cli("init")["preview"])
        self.cli("scan")
        self.cli("storage")
        self.cli("doctor")
        self.assertFalse((self.root / ".dev").exists())
        self.assertFalse(config.HOME.exists())

    def test_plan(self):
        file = self.root / "test.json"
        self.cli("init", "--save-plan", file)
        self.cli("apply", file)
        self.assertTrue((self.root / ".dev/registry.db").exists())
        self.cli("config", "set", "versions.java=21", "--apply")
        with self.assertRaises(ValueError):
            self.cli("apply", file)

    def test_layers(self):
        self.init()
        self.cli("config", "set", "versions.java=21", "--apply")
        cfg = self.project / ".dev-env.toml"
        cfg.write_text('[versions]\njava="17"')
        self.assertEqual(self.cli("config")["config"]["versions"]["java"], "17")
        self.assertEqual(
            self.cli("config", "--set", "versions.java=11")["config"]["versions"]["java"], "11"
        )
        cfg.write_text("[policy]\nauto_install=true")
        with self.assertRaises(ValueError):
            self.cli("config")

    def test_trust(self):
        self.cli("workspace", "trust", "--apply")
        self.assertTrue(self.cli("config")["trusted"])
        self.cli("workspace", "untrust", "--apply")
        self.assertFalse(self.cli("config")["trusted"])

    def test_registration(self):
        self.init()
        base = self.tool()
        self.cli("register", "demo", "1", base, "--exe", "demo.exe", "--apply")
        self.assertIn(str(base.resolve()), self.cli("env")["PATH"])
        with self.assertRaises(ValueError):
            self.cli("remove", "demo", "1", "--apply")
        self.cli("setup", "--apply")
        self.assertFalse((self.project / ".dev-env.lock.json").exists())
        (self.project / ".dev-env.toml").write_text('[requires]\ndemo="1"')
        op = self.cli("setup", "--apply")
        with self.assertRaises(ValueError):
            self.cli("unregister", "demo", "1", "--apply")
        self.cli("rollback", op["id"], "--apply")
        self.cli("unregister", "demo", "1", "--apply")
        self.assertTrue(base.exists())

    def test_migrate(self):
        self.init()
        base = self.tool()
        args = ["migrate", "demo", "1", "--source", base, "--exe", "demo.exe", "--verify"]
        with self.assertRaises(ValueError):
            self.cli(*args, json.dumps([os.environ["COMSPEC"], "/c", "exit 3"]), "--apply")
        self.assertFalse(self.cli("list")["tools"])
        self.assertFalse((self.project / ".dev-env.lock.json").exists())
        op = self.cli(*args, json.dumps([os.environ["COMSPEC"], "/c", "exit 0"]), "--apply")
        self.assertTrue(self.cli("list")["tools"])
        self.cli("rollback", op["id"], "--apply")
        self.assertTrue(base.exists())

    def test_rollback_preflight(self):
        self.init()
        base = self.tool()
        self.cli("register", "android", "1", base, "--exe", "demo.exe", "--apply")
        (self.project / ".dev-env.toml").write_text('[requires]\nandroid="1"')
        props = self.project / "local.properties"
        props.write_text("sdk.dir=old")
        plan = self.root / "planned.json"
        self.cli("setup", "--save-plan", plan)
        props.write_text("sdk.dir=changed")
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.cli("apply", plan)
        op = self.cli("setup", "--apply")
        before = props.read_bytes()
        (self.project / ".dev-env.lock.json").write_text("{}")
        with self.assertRaises(ValueError):
            self.cli("rollback", op["id"], "--apply")
        self.assertEqual(props.read_bytes(), before)

    def test_parallel(self):
        from concurrent.futures import ThreadPoolExecutor

        self.init()
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(lambda n: self.cli("init", "--apply"), range(3)))
        self.assertEqual(len(self.cli("history")), 4)

    def test_sparse(self):
        f = self.root / "sparse"
        f.touch()
        result = subprocess.run(["fsutil", "sparse", "setflag", str(f)], capture_output=True)
        if result.returncode:
            self.skipTest("Sparse files unavailable")
        with f.open("r+b") as fp:
            fp.truncate(10 * 1024**2)
        data = storage.scan(self.root)
        self.assertLess(data["total"]["bytes"], data["total"]["logical"])

    def test_storage(self):
        f = self.root / "测试.txt"
        f.write_bytes(b"x" * 2048)
        os.link(f, self.root / "link")
        shutil.copy2(f, self.root / "other")
        cache = {}
        data = storage.scan(self.root, True, 1, cache)
        self.assertEqual(data["total"]["logical"], 6144)
        self.assertEqual(data["duplicate_logical"], 2048)
        self.assertEqual(storage.scan(self.root, True, 1, cache)["stats"]["reused_hashes"], 2)
        self.assertIn("Dev Env Manager", storage.render(data, "html"))

    def test_junction(self):
        junction = self.project / "cycle"
        subprocess.check_call(["cmd", "/c", "mklink", "/J", str(junction), str(self.root)])
        try:
            self.assertEqual(storage.scan(self.root)["stats"]["skipped_links"], 1)
        finally:
            junction.rmdir()

    def test_protected(self):
        self.init()
        (self.root / ".dev/cache/secret.key").touch()
        self.assertFalse(self.cli("clean")["plan"]["files"])
        with self.assertRaises(ValueError):
            self.cli("config", "--set", "cleanup.protect_project_data=false")

    def test_offline(self):
        with self.assertRaises(ValueError):
            self.cli("search", "node", "--offline")
        with self.assertRaises(ValueError):
            providers.fetch(
                {"checksum": "0" * 64, "url": "https://example.invalid/"}, self.root, {"offline": True}
            )

    def test_bad_checksum(self):
        (self.root / ("0" * 64 + ".zip")).touch()
        with self.assertRaisesRegex(ValueError, "checksum"):
            providers.fetch({"checksum": "0" * 64}, self.root, {"offline": True})

    def test_zip(self):
        f = self.root / "a.zip"
        with zipfile.ZipFile(f, "w") as z:
            z.writestr("../bad", "a")
        with self.assertRaises(ValueError):
            providers.unpack(f, self.root)

    def test_detect(self):
        (self.project / "build.gradle.kts").write_text("compileSdk = 37")
        (self.project / "AGENTS.md").write_text("Protect SDK")
        self.assertEqual(detect.inspect(self.project)["requires"]["android_api"], "37")
        self.assertTrue(detect.inspect(self.project)["review"])

    def test_inherited_rules_and_plan_change(self):
        self.init()
        (self.root / "CLAUDE.md").write_text("Keep SDK local")
        (self.project / "GEMINI.md").write_text("Protect cache")
        for name in [".claude/CLAUDE.md", ".github/copilot-instructions.md"]:
            p = self.project / name
            p.parent.mkdir()
            p.write_text("Isolated toolchain")
        info = self.cli("doctor")
        self.assertEqual(len(info["rule_files"]), 4)
        self.assertEqual(len(info["review"]), 4)
        f = self.root / "plan.json"
        self.cli("setup", "--offline", "--save-plan", f)
        (self.root / "CLAUDE.md").write_text("Keep SDK local\nAnother change")
        with self.assertRaisesRegex(ValueError, "Stale plan"):
            self.cli("apply", f)

    def test_writer_lock_across_processes(self):
        from dev_env_manager.core import writer_lock

        snippet = """from dev_env_manager.core import writer_lock
import sys
from pathlib import Path
try:
    with writer_lock(Path(sys.argv[1]),100):
        print('acquired')
except TimeoutError:
    print('busy')
"""

        def attempt():
            return subprocess.check_output(
                [sys.executable, "-B", "-c", snippet, str(self.root)],
                cwd=Path(__file__).resolve().parents[1] / "scripts",
                text=True,
            ).strip()

        with writer_lock(self.root):
            self.assertEqual(attempt(), "busy")
        self.assertEqual(attempt(), "acquired")

    def test_offline_targets(self):
        script = Path(__file__).resolve().parents[1] / "scripts/skill.py"
        env = {
            **os.environ,
            "HOME": str(self.root),
            "USERPROFILE": str(self.root),
            "CODEX_HOME": str(self.root / ".codex"),
            "CLAUDE_CONFIG_DIR": str(self.root / ".claude"),
            "PYTHONIOENCODING": "cp1252",
        }
        for name, folder in [("agents", ".agents"), ("codex", ".codex"), ("claude-code", ".claude")]:
            cmd = [sys.executable, "-B", script, "install", "--target", name]
            target = self.root / folder / "skills/dev-env-manager"
            self.assertIn(str(target), subprocess.check_output(cmd, env=env).decode("utf-8"))
            self.assertFalse(target.exists())
            subprocess.check_output([*cmd, "--apply"], env=env)
            self.assertTrue((target / "SKILL.md").is_file())

    def test_build_cleanup(self):
        self.init()
        folder = self.project / "build"
        folder.mkdir()
        keep = folder / "debug.jks"
        keep.touch()
        with self.assertRaises(ValueError):
            self.cli("clean", "build")
        keep.rename(folder / "example.class")
        self.assertTrue(self.cli("clean", "build")["plan"]["count"])
        op = self.cli("clean", "build", "--reviewed", "--apply")
        self.assertFalse(folder.exists())
        self.cli("rollback", op["id"], "--apply")
        self.assertTrue((folder / "example.class").exists())

    def test_constraints(self):
        self.assertTrue(providers.match("3.11.4", ">=3.11,<3.12"))
        self.assertFalse(providers.match("3.10.1", ">=3.11"))
        (self.project / "pyproject.toml").write_text('[project]\nrequires-python=">=3.11"')
        self.assertNotIn("python", self.cli("doctor")["missing"])

    def test_record(self):
        self.init()
        self.cli("storage", "--record", "--apply")
        self.assertTrue(self.cli("storage")["history"])

    def test_shell(self):
        for kind in ["powershell", "bash", "cmd"]:
            self.assertIn("PATH", self.cli("env", "--shell", kind))

    def test_global_use_and_fallback(self):
        self.init()
        base = self.tool()
        self.cli("register", "demo", "1", base, "--exe", "demo.exe", "--apply")
        self.cli("config", "set", "versions.demo=1", "--apply")
        preview = run(parse(["global", "use", str(self.root)]))
        self.assertTrue(preview["preview"])
        self.assertEqual(preview["plan"]["tools"], 1)
        self.assertEqual(len(preview["plan"]["outside_dev_tools"]), 1)
        self.assertIsNone(run(parse(["global"]))["global_dev"])
        applied = run(parse(["global", "use", str(self.root / ".dev"), "--apply"]))
        self.assertEqual(Path(applied["global_dev"]), (self.root / ".dev").resolve())
        self.assertTrue(applied["initialized"])
        outside = self.root.parent / "outside_app"
        outside.mkdir()
        cfg = run(parse(["config", "--project", str(outside)]))
        self.assertEqual(cfg["scope"], "global")
        self.assertEqual(cfg["dev"], (self.root / ".dev").resolve())
        self.assertEqual(cfg["config"]["versions"]["demo"], "1")
        self.assertIn(str(base.resolve()), run(parse(["env", "--project", str(outside)]))["PATH"])
        (outside / ".dev-env.toml").write_text('[requires]\ndemo="1"')
        op = run(parse(["setup", "--offline", "--project", str(outside), "--apply"]))
        self.assertTrue((outside / ".dev-env.lock.json").is_file())
        run(parse(["rollback", op["id"], "--project", str(outside), "--apply"]))
        self.assertFalse((outside / ".dev-env.lock.json").exists())
        self.cli("workspace", "trust", "--apply")
        self.assertTrue(self.cli("config")["trusted"])
        self.assertFalse(run(parse(["config", "--project", str(outside)]))["trusted"])
        cleared = run(parse(["global", "clear", "--apply"]))
        self.assertIsNone(cleared["global_dev"])
        self.assertTrue((self.root / ".dev/registry.db").is_file())

    def test_independent_dev_isolation_and_user_defaults(self):
        config.HOME.mkdir(parents=True, exist_ok=True)
        (config.HOME / "config.toml").write_text('[network]\nmirror = "https://mirror.example/"\n')
        gdir = self.root.parent / "global_store"
        custom_sdk = self.root.parent / "shared_sdk_dir"
        init_res = run(
            parse(
                [
                    "global",
                    "init",
                    str(gdir),
                    "--set",
                    "versions.java=21",
                    "--set",
                    f"paths.sdk={custom_sdk}",
                    "--apply",
                ]
            )
        )
        self.assertEqual(Path(init_res["global_dev"]), (gdir / ".dev").resolve())
        uninit = self.root.parent / "uninit_proj"
        uninit.mkdir()
        ucfg = run(parse(["config", "--workspace", str(uninit), "--project", str(uninit)]))
        self.assertFalse(ucfg["initialized"])
        self.assertNotIn("java", ucfg["config"]["versions"])
        self.assertIn(str((gdir / ".dev").resolve()), ucfg["hint"])
        udoc = run(parse(["doctor", "--workspace", str(uninit), "--project", str(uninit)]))
        self.assertFalse(udoc["initialized"])
        self.assertFalse(udoc["issues"])
        self.assertIn(str((gdir / ".dev").resolve()), udoc["hint"])
        indep = self.root.parent / "independent_proj"
        indep.mkdir()
        run(parse(["init", "--project", str(indep), "--apply"]))
        self.assertTrue((indep / ".dev/registry.db").is_file())
        cfg = run(parse(["config", "--project", str(indep)]))
        self.assertEqual(cfg["scope"], "workspace")
        self.assertTrue(cfg["initialized"])
        self.assertNotIn("hint", cfg)
        self.assertEqual(cfg["dev"], (indep / ".dev").resolve())
        self.assertNotIn("java", cfg["config"]["versions"])
        self.assertEqual(cfg["config"]["network"]["mirror"], "https://mirror.example/")
        self.assertEqual(cfg["paths"]["sdk"], (indep / ".dev/sdk").resolve())
        run(parse(["config", "set", "versions.java=17", "--project", str(indep), "--apply"]))
        self.assertEqual(
            run(parse(["config", "--project", str(indep)]))["config"]["versions"]["java"], "17"
        )
        gcfg = run(parse(["config", "--project", str(indep), "--global"]))
        self.assertEqual(gcfg["scope"], "global")
        self.assertTrue(gcfg["initialized"])
        self.assertEqual(gcfg["config"]["versions"]["java"], "21")
        self.assertEqual(gcfg["config"]["network"]["mirror"], "https://mirror.example/")
        self.assertEqual(gcfg["paths"]["sdk"].resolve(), custom_sdk.resolve())
        indep2 = self.root.parent / "independent_plan"
        indep2.mkdir()
        plan = indep2 / "init.json"
        run(parse(["init", "--project", str(indep2), "--save-plan", str(plan)]))
        run(parse(["apply", str(plan), "--project", str(indep2)]))
        self.assertTrue((indep2 / ".dev/registry.db").is_file())
        with patch.dict(os.environ, {"DEVENV_GLOBAL_DEV": str(self.root / ".dev")}):
            self.assertEqual(
                Path(run(parse(["global"]))["global_dev"]), (self.root / ".dev").resolve()
            )

    def test_global_default_init_and_storage(self):
        res = run(parse(["global", "init", "--apply"]))
        self.assertEqual(Path(res["global_dev"]), (config.HOME / ".dev").resolve())
        self.assertTrue(res["initialized"])
        data = run(parse(["storage", "--global"]))
        self.assertIn("total", data)
        with self.assertRaises(ValueError):
            run(parse(["config", "--workspace", str(self.root), "--global"]))
