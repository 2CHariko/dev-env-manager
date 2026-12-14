import json
import os
import re
import shutil
import time
import zipfile
from pathlib import Path

from . import config
from . import providers as api
from .core import check, encoded, signature
from .detect import EXE, inspect, inventory, link, local_tools, rules
from .environment import choose
from .storage import digest, scan


def tree(base):
    files = {}
    for root, dirs, names in os.walk(check(base), onerror=lambda e: (_ for _ in ()).throw(e)):
        for n in dirs + names:
            p = Path(root, n)
            if link(p):
                raise ValueError("Linked item " + str(p))
        for n in names:
            p = Path(root, n)
            files[str(p.relative_to(base))] = digest(p)
    return signature(files)


def row(tool, v, base, managed=False, exe=None, **extra):
    exe = exe or EXE.get(tool)
    if not exe or Path(exe).is_absolute() or ".." in Path(exe).parts or ":" in exe:
        raise ValueError("Specify --exe relative to tool root")
    return dict(
        tool=api.safe(tool), version=api.safe(v), path=str(base), managed=managed, exe=exe, **extra
    )


def find(c, t, v):
    found = [r for r in c.rows() if r["tool"] == t and r["version"] == v]
    if len(found) != 1:
        raise ValueError("Specify exactly one installed version")
    return found[0]


def install_plan(c, t, v):
    r = api.resolve(t, v, c.net)
    return {"release": r, "destination": str(c.target(t, r["version"]))}


def do_install(c, plan):
    r = plan["release"]
    t = r["tool"]
    v = r["version"]
    dst = check(Path(plan["destination"]))
    if any(x["path"] == str(dst) for x in c.rows()) and (dst / EXE[t]).is_file():
        return "Already installed"
    if dst.exists():
        raise ValueError("Unmanaged destination " + str(dst))
    for p in c.paths.values():
        check(p)
    c.undo.append(["created", str(dst)])
    c.journal("pending")
    result = api.install(r, dst, c.paths, c.net)
    marker = c.internal / "owned" / signature(str(dst))
    c.write(marker, encoded(dict(path=str(dst), id=c.id)))
    c.register(
        row(
            t,
            v,
            dst,
            True,
            source=r,
            owner=c.id,
            baseline=tree(dst) if t in ("python", "rust") else None,
        )
    )
    return result


def bind(c, selected):
    p = c.project
    lock = p / ".dev-env.lock.json"
    existing = config.read_json(lock).get("tools", {})
    existing.update({k: r["version"] for k, r in selected.items() if r["version"] != "system"})
    c.write(lock, encoded({"tools": existing}))
    old = [x["path"] for x in c.refs() if x["project"] == str(p)]
    replaced = {x["path"] for x in c.rows() if x["tool"] in selected}
    c.undo.append(["refs", str(p), old])
    c.references(str(p), sorted((set(old) - replaced) | {x["path"] for x in selected.values()}))
    props = p / "android/local.properties" if (p / "android").is_dir() else p / "local.properties"
    if "android" in selected or "flutter" in selected:
        content = props.read_text(encoding="utf8") if props.exists() else ""
        for k, field in [("android", "sdk.dir"), ("flutter", "flutter.sdk")]:
            if k not in selected:
                continue
            base = Path(selected[k]["path"])
            if k == "android" and base.parent.name == "cmdline-tools":
                base = base.parents[1]
            content = "\n".join(
                line for line in content.splitlines() if not line.strip().startswith(field + "=")
            )
            content = (content + "\n" if content else "") + field + "=" + base.as_posix() + "\n"
        c.write(props, content.encode())


def candidates(c):
    now = time.time()
    out = []
    for kind, days in [("downloads", "download_retention_days"), ("cache", "unused_days")]:
        folder = check(c.paths[kind])
        if not folder.exists():
            continue
        for p in folder.iterdir():
            if (
                link(p)
                or not p.is_file()
                or not re.fullmatch(r"(?:[a-f0-9]{40,128}\.zip|[\w-]+\.partial)", p.name)
            ):
                continue
            st = p.stat()
            if now - max(st.st_atime, st.st_mtime) >= c.cfg["storage"][days] * 86400:
                out.append([str(p), st.st_size, st.st_mtime_ns])
    return sorted(out)


def bundle(c, output, offline):
    data = {
        "format": 1,
        "system": "windows-x64",
        "tools": [],
        "sharing": c.cfg["sharing"],
        "projects": {},
    }
    archives = {}
    for r in c.rows():
        item = {k: r[k] for k in ("tool", "version", "exe")}
        item["managed"] = r["managed"]
        if r["managed"] and "source" in r:
            s = r["source"]
            item["source"] = s
            if offline and s["checksum"]:
                archive = api.fetch(s, c.paths["downloads"], dict(c.net, offline=True))
                archives[archive.name] = archive
            elif offline:
                base = Path(r["path"])
                if not r.get("baseline") or tree(base) != r["baseline"]:
                    raise ValueError("Native SDK modified. Export a manifest instead.")
                import tempfile

                with tempfile.TemporaryDirectory() as temporary:
                    zipped = Path(shutil.make_archive(str(Path(temporary) / "runtime"), "zip", base))
                    checksum = digest(zipped)
                    archive = check(c.paths["downloads"] / (checksum + ".zip"))
                    if not archive.exists():
                        shutil.copyfile(zipped, archive)
                    if digest(archive) != checksum:
                        raise ValueError("Conflicting archive")
                item["source"] = {**s, "checksum": checksum, "url": "local-snapshot"}
                archives[archive.name] = archive
        data["tools"].append(item)
    for ref in c.refs():
        p = Path(ref["project"])
        if p.is_relative_to(c.root):
            data["projects"][p.relative_to(c.root).as_posix()] = config.read_json(
                p / ".dev-env.lock.json"
            ).get("tools", {})
    if offline:
        with zipfile.ZipFile(output, "x") as z:
            z.writestr("manifest.json", encoded(data))
            for name, p in archives.items():
                z.write(p, name)
    else:
        with open(output, "xb") as f:
            f.write(encoded(data))


def manifest(path):
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            data = json.loads(z.read("manifest.json"))
    else:
        data = config.read_json(path)
    if data.get("system") != "windows-x64" or data.get("format") != 1:
        raise ValueError("Unsupported manifest")
    return data


def snapshots(c):
    return {
        **{
            "rules/" + p.relative_to(c.root).as_posix(): digest(check(p))
            for p in rules(c.project, c.root)
        },
        **{
            f: digest(check(c.project / f)) if (c.project / f).is_file() else None
            for f in (
                ".dev-env.lock.json",
                "local.properties",
                "android/local.properties",
                ".dev-env.toml",
            )
        },
    }


def combine_dict(d, x):
    for k, z in x.items():
        if isinstance(z, dict):
            combine_dict(d.setdefault(k, {}), z)
        else:
            d[k] = z


def init_dev(c, sets=()):
    for path in [*c.paths.values(), *(c.dev / n for n in ("logs", "reports", "plans"))]:
        check(path).mkdir(parents=True, exist_ok=True)
    if not (c.dev / "config.toml").exists():
        initial = {"schema_version": 1}
        for spec in sets:
            combine_dict(initial, config.override(spec))
        c.write(c.dev / "config.toml", config.dump(initial).encode())


def make(c):
    a = c.args
    cmd = a.cmd
    args = a.items
    t = args[0] if args else ""
    v = args[1] if len(args) > 1 else "latest"
    if cmd == "init":
        return dict(dev=str(c.dev), scope=c.scope, create=[str(c.dev), *map(str, c.paths.values())])
    if cmd == "workspace":
        if t not in ("add", "use", "trust", "untrust"):
            raise ValueError("Expected add/use/trust/untrust")
        return dict(action=t, root=str(c.root))
    if cmd == "config":
        if t != "set":
            raise ValueError("config set KEY=VALUE")
        new = config.read(c.dev / "config.toml")
        config.load(c.root, c.project, [v], c.dev)
        combine_dict(new, config.override(v))
        return dict(key=v.split("=")[0], target=str(c.dev / "config.toml"), change=signature(new))
    if cmd == "register":
        r = row(t, v, Path(args[2]).resolve(strict=True), exe=a.exe)
        if not (Path(r["path"]) / r["exe"]).is_file():
            raise ValueError("Missing executable")
        return r
    if cmd in ("install", "update", "licenses"):
        if cmd == "licenses" and not a.component:
            raise ValueError("Specify android VERSION and at least one --component")
        if a.component:
            if t != "android" or c.net["offline"]:
                raise ValueError("Android components require online sdkmanager")
            from . import android

            sdk = find(c, t, v)
            home = check(Path(sdk["path"]))
            if home.parent.name != "cmdline-tools" or not (home / "bin/sdkmanager.bat").is_file():
                raise ValueError("Expected a versioned Android command-line tools directory")
            packages = android.validate(a.component)
            requirements, unknown = android.requirements(packages, c.net)
            return dict(
                sdk=sdk,
                packages=packages,
                requirements=requirements,
                unresolved=unknown,
                rollback="external package changes excluded",
            )
        return install_plan(c, t, v)
    if cmd in ("remove", "unregister"):
        r = find(c, t, v)
        if r["managed"] != (cmd == "remove"):
            raise ValueError("Use remove for managed, unregister for references")
        if any(Path(x["path"]) == Path(r["path"]) for x in c.refs()):
            raise ValueError("Tool still referenced")
        if r["managed"]:
            p = check(Path(r["path"]))
            owner = config.read_json(c.internal / "owned" / signature(str(p)))
            if owner.get("id") != r.get("owner") or owner.get("path") != str(p):
                raise ValueError("Ownership not verified")
            if not a.no_external_refs:
                raise ValueError("Verify external usage then specify --no-external-refs")
            from .detect import SKIP, subdirs

            for base, dirs, files in os.walk(c.root, onerror=lambda e: (_ for _ in ()).throw(e)):
                subdirs(base, dirs, SKIP)
                f = Path(base) / ".dev-env.lock.json"
                if f.name in files and config.read_json(f).get("tools", {}).get(t) == v:
                    raise ValueError("Referenced by " + str(f))
        return r
    if cmd == "setup":
        env = choose(c, c.rows())
        env.pop("env")
        env["before"] = snapshots(c)
        env["selected"] = {k: v for k, v in env["selected"].items() if k in env["requested"]}
        env["install"] = [
            install_plan(c, k, w)
            for k, w in env["missing"].items()
            if re.fullmatch(r"[\d.]+|latest|stable|[<>=!\d., ]+", w) and not c.net["offline"]
        ]
        return env
    if cmd == "migrate":
        if not args:
            inv = (
                inventory(c.root, c.cfg["workspace"]["exclude"])
                if c.root == c.project
                else {"tools": local_tools(c.project), "projects": [inspect(c.project, c.root)]}
            )
            return dict(
                candidates=inv["tools"],
                review=[p for p in inv["projects"] if p["review"] or p["scripts"]],
                strategy="Copy, verify, bind and retain source",
            )
        if not a.source:
            raise ValueError("Specify --source")
        if v == "latest":
            raise ValueError("Migration requires exact version")
        src = check(Path(a.source).absolute()).resolve(strict=True)
        dst = check(c.target(api.safe(t), api.safe(v)))
        if (
            not src.is_relative_to(c.project)
            or dst.is_relative_to(src)
            or src.is_relative_to(dst)
            or not src.is_dir()
        ):
            raise ValueError("Unsafe migration source")
        meta = inspect(c.project, c.root)
        return dict(
            before=snapshots(c),
            source=str(src),
            target=row(t, v, dst, exe=a.exe),
            sha256=tree(src),
            review=meta["review"],
            scripts=meta["scripts"],
            verify=a.verify,
        )
    if cmd == "clean":
        files = candidates(c) if not t else []
        review = []
        count = len(files)
        if t:
            if t not in ("build", "target", "node_modules", ".dart_tool", "__pycache__", "out/build"):
                raise ValueError("Specify a supported project cache")
            p = check(c.project / t)
            if not p.is_dir() or p == c.root:
                raise ValueError("Missing project cache")
            review = inspect(c.project, c.root)["review"]
            stats = scan(p)
            if stats["errors"] or stats["stats"].get("skipped_links"):
                raise ValueError("Cache contains unreadable paths or links")
            for base, dirs, names in os.walk(p):
                if set(dirs) & {".git", ".local", "data", "keystore", "saves"} or any(
                    x.lower().endswith(
                        (".key", ".p12", ".jks", ".keystore", ".pem", ".sqlite", ".db", ".env")
                    )
                    for x in names
                ):
                    raise ValueError("Protected project content")
            files = [[str(p), stats["total"]["bytes"], tree(p)]]
            count = stats["total"]["files"]
        return dict(
            files=files,
            review=review,
            count=count,
            bytes=sum(x[1] for x in files),
            reclaimable_after_move=0,
            recovery="rollback before manual purge",
        )
    if cmd == "rollback":
        if not re.fullmatch("[a-f0-9]{32}", t):
            raise ValueError("Bad operation id")
        rec = config.read_json(c.internal / (t + ".json"))
        rec_dev = rec.get("dev") or (str(Path(rec["root"]) / ".dev") if rec.get("root") else "")
        if rec.get("status") not in ("done", "pending") or not rec_dev or not config.same_path(rec_dev, c.dev):
            raise ValueError("Unknown operation")
        if c.query("select 1 from operations where id=? and status='rolled back'", (t,)):
            raise ValueError("Already rolled back")
        return rec
    if cmd == "restore":
        f = Path(t).resolve(strict=True)
        data = manifest(f)
        items = []
        for r in data["tools"]:
            if not r["managed"] or not r.get("source"):
                continue
            name = api.safe(r["tool"])
            ver = api.safe(r["version"])
            if name not in api.SUPPORTED:
                raise ValueError("Unknown provider")
            if zipfile.is_zipfile(f):
                s = r["source"]
                if (
                    s["tool"] != name
                    or s["version"] != ver
                    or not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}|[0-9a-f]{128}", s["checksum"])
                ):
                    raise ValueError("Invalid bundle metadata")
                items.append(dict(release=s, destination=str(c.target(name, ver))))
            else:
                items.append(install_plan(c, name, ver))
        return dict(
            file=str(f),
            sha256=digest(f),
            install=items,
            manual=[r["tool"] for r in data["tools"] if not r.get("source")],
            projects=data["projects"],
            sharing=data["sharing"],
        )
    raise ValueError("Unsupported command")


def apply(c, plan):
    a = c.args
    cmd = a.cmd
    if "before" in plan and snapshots(c) != plan["before"]:
        raise ValueError("Project files changed")
    if cmd == "init":
        init_dev(c, a.set)
    elif cmd == "config":
        p = c.dev / "config.toml"
        new = config.read(p)
        d = new
        k, v = a.items[1].split("=", 1)
        for part in k.split(".")[:-1]:
            d = d.setdefault(part, {})
        parsed = config.override(a.items[1])
        for part in k.split("."):
            parsed = parsed[part]
        d[k.split(".")[-1]] = parsed
        if signature(new) != plan["change"]:
            raise ValueError("Config changed")
        c.write(p, config.dump(new).encode())
    elif cmd == "register":
        c.register(plan)
    elif cmd in ("install", "update"):
        if "packages" in plan:
            sdk = plan["sdk"]
            if not sdk["managed"] or config.read_json(c.internal / "owned" / signature(sdk["path"])).get(
                "id"
            ) != sdk.get("owner"):
                raise ValueError("Cannot modify registered tool")
            from .android import status

            if status(plan)["status"] != "ready":
                raise ValueError("Android licenses changed. Repeat preflight.")
            home = check(Path(sdk["path"]))
            check(home / "bin/sdkmanager.bat")
            return api.components(
                home,
                plan["packages"],
                {
                    **os.environ,
                    **choose(c, c.rows())["env"],
                    "ANDROID_HOME": str(home.parents[1]),
                    "ANDROID_SDK_ROOT": str(home.parents[1]),
                },
            )
        return do_install(c, plan)
    elif cmd in ("remove", "unregister"):
        r = find(c, plan["tool"], plan["version"])
        if r != plan or any(x["path"] == r["path"] for x in c.refs()):
            raise ValueError("Reference changed")
        c.undo.append(["register", r["path"], json.dumps(r)])
        c.db.execute("delete from tools where path=?", (r["path"],))
        if r["managed"]:
            c.stash(Path(r["path"]))
    elif cmd == "setup":
        if (plan["review"] or plan["scripts"]) and not a.reviewed:
            raise ValueError("Review project requirements first (--reviewed)")
        for item in plan["install"]:
            do_install(c, item)
        env = choose(c, c.rows())
        if env["issues"]:
            raise ValueError(str(env["issues"]))
        selected = {k: v for k, v in env["selected"].items() if k in env["requested"]}
        if selected:
            bind(c, selected)
    elif cmd == "migrate":
        if "source" not in plan:
            raise ValueError("Select one tool and --source")
        if (plan["review"] or plan["scripts"]) and not a.reviewed:
            raise ValueError("Review scripts and restrictions first (--reviewed)")
        if not a.verify:
            raise ValueError("Provide --verify JSON command array")
        r = plan["target"]
        dst = Path(r["path"])
        if tree(Path(plan["source"])) != plan["sha256"]:
            raise ValueError("Source changed")
        if dst.exists():
            if tree(dst) != plan["sha256"]:
                raise ValueError("Destination differs")
        else:
            shutil.copytree(plan["source"], dst, symlinks=True)
            c.undo.append(["created", str(dst)])
            c.journal("pending")
            if tree(dst) != plan["sha256"]:
                raise ValueError("Copy verification failed")
        if not any(x["path"] == str(dst) for x in c.rows()):
            c.register(r)
        if not (dst / r["exe"]).is_file():
            raise ValueError("Missing tool executable")
        bind(c, {r["tool"]: r})
        env = choose(c, c.rows())
        if env["selected"].get(r["tool"], {}).get("path") != str(dst):
            raise ValueError("Project version override")
        return api.command(a.verify, {**os.environ, **env["env"]}, c.project)
    elif cmd == "clean":
        if a.items and not a.reviewed:
            raise ValueError("Review project rules and verify disposable outputs (--reviewed)")
        if plan != make(c):
            raise ValueError("Candidates changed")
        for p, _, _ in plan["files"]:
            c.stash(Path(p))
    elif cmd == "rollback":
        c.reverse(list(plan["undo"]))
        c.db.execute("update operations set status='rolled back' where id=?", (plan["id"],))
    elif cmd == "restore":
        path = Path(plan["file"])
        if digest(path) != plan["sha256"]:
            raise ValueError("Bundle changed")
        if zipfile.is_zipfile(path):
            if not a.trusted_bundle:
                raise ValueError("Verify bundle origin before using --trusted-bundle")
            c.net["offline"] = True
            with zipfile.ZipFile(path) as z:
                for x in plan["install"]:
                    name = x["release"]["checksum"] + ".zip"
                    dst = check(c.paths["downloads"] / name)
                    dst.parent.mkdir(exist_ok=True, parents=True)
                    if not dst.exists():
                        with z.open(name) as src, dst.open("xb") as f:
                            shutil.copyfileobj(src, f)
                        c.undo.append(["created", str(dst)])
        for x in plan["install"]:
            do_install(c, x)
        if a.restore_projects:
            cfg = config.read(c.dev / "config.toml")
            cfg["sharing"] = plan["sharing"]
            c.write(c.dev / "config.toml", config.dump(cfg).encode())
            config.load(c.root, c.project, dev=c.dev)
            for relative, pins in plan["projects"].items():
                dest = check(c.root / relative)
                if not dest.is_relative_to(c.root) or not dest.is_dir():
                    raise ValueError("Missing project " + relative)
                c.write(dest / ".dev-env.lock.json", encoded({"tools": pins}))
                c.references(
                    str(dest), [r["path"] for r in c.rows() if pins.get(r["tool"]) == r["version"]]
                )
