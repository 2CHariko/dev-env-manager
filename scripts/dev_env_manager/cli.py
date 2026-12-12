import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

from . import __version__, actions, config, providers, storage
from .core import Context, atomic, check, encoded, signature, writer_lock
from .detect import inventory
from .environment import choose, shell

COMMANDS = "init scan doctor list search install licenses register unregister update remove setup env run migrate storage clean config workspace export restore history apply rollback report".split()


def parse(argv):
    cli = argparse.ArgumentParser(
        prog="devenv", description="Windows SDK and workspace manager. Mutations preview unless --apply."
    )
    cli.add_argument("--version", action="version", version=__version__)
    cli.add_argument("cmd", choices=COMMANDS)
    cli.add_argument("items", nargs="*", help="tool [version] [path] or command operands")
    for name in ("workspace", "project", "output", "exe", "source", "save-plan", "exclude", "from-scan"):
        cli.add_argument("--" + name)
    for name in (
        "offline",
        "verbose",
        "json",
        "apply",
        "deep",
        "record",
        "reviewed",
        "no-external-refs",
        "trusted-bundle",
        "restore-projects",
        "bundle",
        "auto",
    ):
        cli.add_argument("--" + name, action="store_true")
    cli.add_argument("--component", action="append", default=[])
    cli.add_argument(
        "--review-licenses",
        action="store_true",
        help="Open interactive Android license review before applying a component plan",
    )
    cli.add_argument("--set", action="append", default=[])
    cli.add_argument("--min-mib", type=float, default=1)
    cli.add_argument("--format", choices=["html", "md", "json"], default="html")
    cli.add_argument("--shell", choices=["powershell", "cmd", "bash"])
    cli.add_argument("--verify", type=json.loads)
    sep = argv.index("--") if "--" in argv else len(argv)
    a = cli.parse_intermixed_args(argv[:sep])
    a.child = argv[sep + 1 :]
    if a.verify and (not isinstance(a.verify, list) or not all(isinstance(x, str) for x in a.verify)):
        raise ValueError("--verify expects JSON string array")
    return a


def output(path, value):
    if not path:
        return value
    with check(Path(path)).open("xb") as f:
        f.write(value.encode() if isinstance(value, str) else encoded(value))
    return dict(output=str(path))


def workspace(c, plan):
    state = config.state()
    root = str(c.root)
    op = plan["action"]
    roots = state.setdefault("roots", [])
    trusted = state.setdefault("trusted", [])
    if root not in roots:
        roots.append(root)
    if op == "use":
        state["active"] = root
    if op == "trust" and root not in trusted:
        trusted.append(root)
    if op == "untrust" and root in trusted:
        trusted.remove(root)
    atomic(config.HOME / "workspaces.json", encoded(state))
    return state


def run(a):
    if a.apply or a.cmd == "apply" or (a.cmd == "run" and a.auto):
        root, _ = config.locate(a.workspace, a.project)
        a.workspace = str(root)
        with writer_lock(root):
            return dispatch(a)
    return dispatch(a)


def dispatch(a):
    interactive = a.review_licenses
    if interactive and (
        a.json or a.cmd not in ("apply", "install", "update") or not (a.apply or a.cmd == "apply")
    ):
        raise ValueError("--review-licenses requires an interactive component apply without --json")
    c = Context(a)
    cmd = a.cmd
    items = a.items
    excluded = c.cfg["workspace"]["exclude"] + ([a.exclude] if a.exclude else [])
    if cmd == "workspace" and not items:
        return config.state()
    if cmd == "config" and items[:1] != ["set"]:
        if c.net.get("proxy"):
            c.net["proxy"] = "***"
        return dict(config=c.cfg, origins=c.orig, paths=c.paths, trusted=c.trusted)
    if cmd == "scan":
        return output(a.output, inventory(c.root, excluded))
    if cmd in ("storage", "report"):
        if a.from_scan:
            if a.record:
                raise ValueError("Cannot record imported scan")
            data = config.read_json(Path(a.from_scan))
        else:
            cache = dict(c.query("select k,val from hashes")) if a.deep else {}
            data = storage.scan(c.root, a.deep, int(a.min_mib * storage.M), cache, excluded)
        data["history"] = [x[0] for x in c.query("select bytes from scans order by ts")]
        data["tools"] = c.rows()
        data["warnings"] = []
        for k, n in [
            ("warning_threshold_gib", data["total"]["bytes"]),
            ("cache_limit_gib", data["cache_candidates"]),
        ]:
            if n > c.cfg["storage"][k] * 1024**3:
                data["warnings"].append(k + " exceeded")
        if a.record:
            if not a.apply:
                raise ValueError("Use --record --apply")
            with c.transaction({"scan": data["time"]}):
                c.db.execute("insert into scans values (?,?)", (data["time"], data["total"]["bytes"]))
                c.db.executemany("insert or replace into hashes values (?,?)", cache.items())
        return output(a.output, data if cmd == "storage" else storage.render(data, a.format))
    if cmd == "list":
        return dict(tools=c.rows(), references=c.refs())
    if cmd == "history":
        return c.query("select id,ts,action,status from operations order by rowid desc")
    if cmd == "search":
        return providers.catalog(items[0], items[1] if len(items) > 1 else "latest", c.net)
    if cmd in ("doctor", "env", "run"):
        e = choose(c, c.rows())
        if cmd == "env":
            return shell(e["env"], a.shell) if a.shell else e["env"]
        if cmd == "doctor":
            e.pop("env")
            return e
        if not a.child:
            raise ValueError("run -- PROGRAM [args]")
        if a.auto and e["missing"]:
            if not (c.trusted and c.cfg["policy"]["auto_install"]) or e["review"] or a.set:
                raise ValueError(
                    "Auto-install requires trusted opt-in without overrides or project restrictions"
                )
            if any(not __import__("re").fullmatch(r"[\d.]+", x) for x in e["missing"].values()):
                raise ValueError("Pin explicit tool versions for auto-install")
            plan = [actions.install_plan(c, k, v) for k, v in e["missing"].items()]
            with c.transaction(plan):
                for item in plan:
                    actions.do_install(c, item)
            e = choose(c, c.rows())
        if e["issues"]:
            raise ValueError(str(e["issues"]))
        env = {**os.environ, **e["env"]}
        exe = shutil.which(a.child[0], path=env["PATH"])
        if not exe:
            raise ValueError("Executable not found")
        return subprocess.run([exe, *a.child[1:]], cwd=c.project, env=env).returncode
    if cmd == "export":
        if not a.output:
            raise ValueError("Specify --output")
        if not a.apply:
            return dict(output=a.output, offline_bundle=a.bundle, tools=len(c.rows()))
        actions.bundle(c, check(Path(a.output)), a.bundle)
        return {"output": a.output}
    if cmd == "apply":
        saved = config.read_json(Path(items[0]))
        if saved["root"] != str(c.root) or saved["project"] != str(c.project):
            raise ValueError("Plan context mismatch")
        if saved.get("preview") is None:
            raise ValueError("Missing preview")
        a = argparse.Namespace(**saved["params"])
        if (
            a.cmd
            not in "init workspace register unregister install update remove clean migrate setup restore rollback".split()
        ):
            raise ValueError("Invalid plan command")
        a.apply = True
        a.save_plan = None
        a.output = None
        c = Context(a)
        cmd = a.cmd
        if saved["root"] != str(c.root) or saved["project"] != str(c.project):
            raise ValueError("Plan context changed")
        plan = actions.make(c)
        if signature(saved["preview"]) != signature(plan) or saved["hash"] != signature(
            [saved["params"], plan, c.cfg]
        ):
            raise ValueError("Stale plan")
    else:
        plan = actions.make(c)
    info = None
    if "packages" in plan and cmd in ("install", "update", "licenses"):
        from .android import preflight

        info = preflight(c, plan, interactive)
        if cmd == "licenses":
            if a.apply or a.save_plan:
                raise ValueError("licenses is read-only. Save a component install plan instead.")
            if a.output:
                return dict(status=info["status"], **output(a.output, info))
            return info
        if a.apply and info["status"] != "ready":
            info["resume"] = (
                "Review licenses in a terminal, then rerun the original command or saved plan."
                if not info["unresolved"]
                else "Check the component identifiers and stable channel metadata."
            )
            return info
    elif interactive:
        raise ValueError("--review-licenses requires Android components")
    if not a.apply:
        if a.save_plan:
            if cmd == "config":
                raise ValueError("Use config set --apply")
            output(
                a.save_plan,
                dict(
                    params=vars(a),
                    root=str(c.root),
                    project=str(c.project),
                    hash=signature([vars(a), plan, c.cfg]),
                    preview=plan,
                ),
            )
        return output(a.output, dict(preview=True, plan=plan, **({"licenses": info} if info else {})))
    if cmd == "workspace":
        with writer_lock(config.HOME):
            return workspace(c, plan)
    with c.transaction(plan):
        result = actions.apply(c, plan)
    return dict(id=c.id, status="done", result=result)


def main():
    a = parse(sys.argv[1:])
    try:
        if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64"):
            raise ValueError("Windows x64 required")
        value = run(a)
        if type(value) == int:
            return value
        if isinstance(value, str) and not a.json:
            print(value)
        else:
            print(
                json.dumps(
                    value,
                    indent=None if a.json else 2,
                    ensure_ascii=not sys.stdout.isatty(),
                    default=str,
                )
            )
        if isinstance(value, dict) and value.get("status") in ("license_required", "unresolved"):
            return 3 if value["status"] == "license_required" else 4
        return 0
    except (Exception, KeyboardInterrupt) as e:
        if a.verbose:
            traceback.print_exc()
        msg = str(e) or type(e).__name__
        print(json.dumps({"error": msg}) if a.json else "Error: " + msg, file=sys.stderr)
        return 1
