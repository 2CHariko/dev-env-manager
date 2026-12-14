import argparse
import contextlib
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import traceback
from pathlib import Path

from . import __version__, actions, config, providers, storage
from .core import Context, atomic, check, encoded, lock_target, signature, writer_lock
from .detect import inventory
from .environment import choose, shell

COMMANDS = "init scan doctor list search install licenses register unregister update remove setup env run migrate storage clean config workspace global export restore history apply rollback report".split()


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
    cli.add_argument("--global", dest="global_", action="store_true")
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


def global_status():
    st = config.state()
    env_val = os.environ.get("DEVENV_GLOBAL_DEV") or None
    configured = st.get("global_dev")
    eff = config.global_dev_path()
    return dict(
        global_dev=str(eff) if eff else None,
        configured=configured,
        env_override=env_val,
        exists=bool(eff and eff.is_dir()),
        initialized=bool(
            eff and (eff / "config.toml").is_file() and (eff / "registry.db").is_file()
        ),
    )


def inspect_dev_db(dev):
    dbfile = dev / "registry.db"
    if not dbfile.is_file():
        return [], []
    with contextlib.closing(sqlite3.connect(dbfile.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("pragma trusted_schema=off")
        tools = [json.loads(r[0]) for r in db.execute("select value from tools").fetchall()]
        refs = [
            dict(project=p, path=q) for p, q in db.execute("select project,path from refs").fetchall()
        ]
    return tools, refs


def resolve_global_use_target(a):
    if len(a.items) > 1:
        raw = Path(a.items[1])
    elif a.workspace:
        raw = Path(a.workspace)
    else:
        proj = Path(a.project or ".").resolve(strict=True)
        raw = next((x for x in [proj, *proj.parents] if (x / ".dev/config.toml").is_file()), proj)
    raw = check(raw.resolve(strict=True))
    if not raw.is_dir():
        raise ValueError("Target is not a directory")
    if (raw / "config.toml").is_file() or (raw / "registry.db").is_file():
        return raw
    candidate = check(raw / ".dev")
    if (candidate / "config.toml").is_file() or (candidate / "registry.db").is_file():
        return candidate
    raise ValueError("Target is not an initialized .dev directory")


def handle_global(a):
    if a.review_licenses:
        raise ValueError("--review-licenses requires Android components")
    items = a.items
    if not items:
        return output(a.output, global_status())
    if a.save_plan:
        raise ValueError("Use global ... --apply")
    op = items[0]
    if op not in ("use", "init", "clear"):
        raise ValueError("Expected use/init/clear")
    prev = config.state().get("global_dev")
    if op == "clear":
        plan = dict(action="clear", previous=prev, global_dev=None)
        if not a.apply:
            return output(a.output, dict(preview=True, plan=plan))
        with writer_lock(config.HOME / "workspaces.json"):
            st = config.state()
            st.pop("global_dev", None)
            atomic(config.HOME / "workspaces.json", encoded(st))
        return dict(action="clear", **global_status())
    if op == "use":
        dev = resolve_global_use_target(a)
        tools, refs = inspect_dev_db(dev)
        outside = [
            dict(tool=r["tool"], version=r["version"], path=r["path"])
            for r in tools
            if not Path(r["path"]).resolve().is_relative_to(dev.resolve())
        ]
        plan = dict(
            action="use",
            global_dev=str(dev),
            previous=prev,
            tools=len(tools),
            references=len(refs),
            outside_dev_tools=outside,
        )
        if not a.apply:
            return output(a.output, dict(preview=True, plan=plan))
        with writer_lock(config.HOME / "workspaces.json"):
            st = config.state()
            st["global_dev"] = str(dev)
            atomic(config.HOME / "workspaces.json", encoded(st))
        return dict(action="use", **global_status())
    if len(items) > 1:
        raw = Path(items[1]).absolute()
        dev = raw if raw.name.lower() == ".dev" else raw / ".dev"
    elif a.workspace:
        dev = Path(a.workspace).absolute() / ".dev"
    else:
        dev = (config.HOME / ".dev").absolute()
    dev = check(dev).resolve()
    cfg, _ = config.load(dev.parent, dev.parent, a.set, dev)
    paths = config.paths(dev.parent, dev.parent, cfg, dev)
    plan = dict(
        action="init",
        global_dev=str(dev),
        previous=prev,
        create=[str(dev), *map(str, paths.values())],
    )
    if not a.apply:
        return output(a.output, dict(preview=True, plan=plan))
    with writer_lock(lock_target(dev)):
        c = Context(a, (dev.parent, dev.parent, dev, "global"))
        with c.transaction(plan):
            actions.init_dev(c, a.set)
        with writer_lock(config.HOME / "workspaces.json"):
            st = config.state()
            st["global_dev"] = str(dev)
            atomic(config.HOME / "workspaces.json", encoded(st))
    return dict(id=c.id, status="done", action="init", **global_status())


def run(a):
    if a.cmd == "global":
        return handle_global(a)
    if a.apply or a.cmd == "apply" or (a.cmd == "run" and a.auto):
        allow_global = a.cmd != "init"
        if a.cmd == "apply" and a.items:
            saved = config.read_json(Path(a.items[0]))
            allow_global = saved.get("params", {}).get("cmd") != "init"
        resolved = config.resolve(a.workspace, a.project, a.global_, allow_global)
        with writer_lock(lock_target(resolved[2])):
            return dispatch(a, resolved)
    return dispatch(a)


def dev_hint(c):
    if (c.dev / "registry.db").is_file() or not c.args.workspace:
        return None
    alt = next(
        (x / ".dev" for x in [c.project, *c.project.parents] if (x / ".dev/registry.db").is_file()),
        None,
    )
    if alt is None:
        gdev = config.global_dev_path()
        if gdev is not None and (gdev / "registry.db").is_file():
            alt = gdev
    if alt is not None and not config.same_path(alt, c.dev):
        return (
            f"Workspace .dev is not initialized. Omit --workspace to use {alt}, or run init --apply."
        )
    return None


def dispatch(a, resolved=None):
    interactive = a.review_licenses
    if interactive and (
        a.json or a.cmd not in ("apply", "install", "update") or not (a.apply or a.cmd == "apply")
    ):
        raise ValueError("--review-licenses requires an interactive component apply without --json")
    c = Context(a, resolved)
    cmd = a.cmd
    items = a.items
    excluded = c.cfg["workspace"]["exclude"] + ([a.exclude] if a.exclude else [])
    if cmd == "workspace" and not items:
        return config.state()
    if cmd == "config" and items[:1] != ["set"]:
        if c.net.get("proxy"):
            c.net["proxy"] = "***"
        info = dict(
            config=c.cfg,
            origins=c.orig,
            paths=c.paths,
            trusted=c.trusted,
            scope=c.scope,
            dev=c.dev,
            initialized=(c.dev / "registry.db").is_file(),
            global_dev=config.global_dev_path(),
        )
        if hint := dev_hint(c):
            info["hint"] = hint
        return info
    if cmd == "scan":
        return output(a.output, inventory(c.root, excluded))
    if cmd in ("storage", "report"):
        if a.from_scan:
            if a.record:
                raise ValueError("Cannot record imported scan")
            data = config.read_json(Path(a.from_scan))
        else:
            cache = dict(c.query("select k,val from hashes")) if a.deep else {}
            scan_root = c.dev if (a.global_ and not a.project) else c.root
            data = storage.scan(scan_root, a.deep, int(a.min_mib * storage.M), cache, excluded)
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
            e["scope"] = c.scope
            e["dev"] = str(c.dev)
            e["initialized"] = (c.dev / "registry.db").is_file()
            if hint := dev_hint(c):
                e["hint"] = hint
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
        saved_dev = saved.get("dev") or str(Path(saved["root"]) / ".dev")
        if (
            saved["root"] != str(c.root)
            or saved["project"] != str(c.project)
            or not config.same_path(saved_dev, c.dev)
        ):
            raise ValueError("Plan context mismatch")
        if saved.get("preview") is None:
            raise ValueError("Missing preview")
        a = argparse.Namespace(**saved["params"])
        a.global_ = getattr(a, "global_", False)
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
        if (
            saved["root"] != str(c.root)
            or saved["project"] != str(c.project)
            or not config.same_path(saved_dev, c.dev)
        ):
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
                    dev=str(c.dev),
                    hash=signature([vars(a), plan, c.cfg]),
                    preview=plan,
                ),
            )
        return output(a.output, dict(preview=True, plan=plan, **({"licenses": info} if info else {})))
    if cmd == "workspace":
        with writer_lock(config.HOME / "workspaces.json"):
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
