import os
import re
import shlex
import shutil
import sys
from pathlib import Path

from .config import expand, read_json
from .detect import EXE, inspect
from .providers import SUPPORTED, match, numeric


def choose(ctx, rows):
    cfg = ctx.cfg
    p = ctx.project
    meta = inspect(p, ctx.root)
    pins = read_json(p / ".dev-env.lock.json").get("tools", {})
    req = {**meta["requires"], **cfg["versions"], **pins, **cfg["requires"]}
    for name, types in {
        "java": {"gradle", "java", "maven", "kotlin", "android"},
        "node": {"node", "pnpm", "yarn"},
        "python": {"python", "venv", "poetry"},
        "android": {"android"},
        "go": {"go"},
        "rust": {"rust"},
        "dotnet": {"dotnet"},
        "flutter": {"flutter"},
    }.items():
        if types.intersection(meta["types"]):
            req.setdefault(name, "latest")
    mode = cfg["workspace"]["mode"]
    share = cfg["sharing"]
    selected = {}
    issues = []
    missing = {}
    local = p / ".dev-local"
    variables = {"workspace": ctx.root, "project": p, "dev": ctx.dev, **ctx.paths}
    for name, x in cfg["custom_tools"].items():
        if x.get("enabled", True):
            base = (p / expand(x["path"], variables)).resolve()
            rows = rows + [
                dict(
                    tool=name,
                    version=str(x.get("version", "custom")),
                    path=str(base),
                    exe=x["executable"],
                    managed=False,
                )
            ]
            req.setdefault(name, "latest")
    for name in sorted(
        set(req) if ctx.args.cmd in ("setup", "migrate") else {r["tool"] for r in rows} | set(req)
    ):
        if name in ("android_api", "ndk", "gradle", "android_build_tools"):
            continue
        requested = str(req.get(name, "latest"))
        candidates = [r for r in rows if r["tool"] == name and match(r["version"], requested)]
        isolated = mode == "isolated" or (
            mode == "hybrid"
            and not share.get(
                {"java": "jdk", "android": "android_sdk"}.get(name, name),
                cfg["policy"]["prefer_shared_sdk"],
            )
        )
        candidates = [
            r
            for r in candidates
            if (
                (
                    Path(r["path"]).is_relative_to(p / ".dev-local")
                    or (
                        not r["managed"]
                        and Path(r["path"]).is_relative_to(p)
                        and not Path(r["path"]).is_relative_to(ctx.dev)
                    )
                )
                if isolated
                else ".dev-local" not in Path(r["path"]).parts
            )
        ]
        system = (
            shutil.which(Path(EXE.get(name, "unknown.exe")).name)
            if name in EXE and not isolated and cfg["policy"]["allow_system_tools"]
            else None
        )
        if (
            name == "python"
            and not isolated
            and cfg["policy"]["allow_system_tools"]
            and not candidates
            and match(platform_version := sys.version.split()[0], requested)
        ):
            candidates = [
                dict(
                    tool=name,
                    path=str(Path(sys.executable).parent),
                    version=platform_version,
                    exe=Path(sys.executable).name,
                    managed=False,
                )
            ]
        if system and (
            mode == "system"
            and not candidates
            or (not candidates and name in req and requested == "latest")
        ):
            if requested != "latest":
                issues.append(f"{name}: system version not verified against {requested}")
                continue
            exe = Path(system)
            base = exe.parents[len(Path(EXE[name]).parts) - 1]
            candidates = [
                dict(
                    tool=name,
                    path=str(base),
                    version="system",
                    exe=str(exe.relative_to(base)),
                    managed=False,
                )
            ]
        if not candidates:
            if name in req:
                issues.append(f"{name}: missing {requested}")
                if name in SUPPORTED:
                    missing[name] = requested
            continue
        row = max(
            candidates,
            key=lambda r: (
                not r["managed"] and cfg["policy"]["prefer_existing_installation"],
                numeric(r["version"]),
            ),
        )
        if not (Path(row["path"]) / row["exe"]).is_file():
            issues.append(f"{name}: executable missing")
            continue
        selected[name] = row
    env = {}
    bins = []
    for k, r in selected.items():
        base = Path(r["path"])
        bins.append(str((base / r["exe"]).parent))
        for extra in cfg["custom_tools"].get(k, {}).get("add_to_path", []):
            bins.append(str(base / extra))
        key = {
            "java": "JAVA_HOME",
            "go": "GOROOT",
            "dotnet": "DOTNET_ROOT",
            "flutter": "FLUTTER_ROOT",
            "qt": "QTDIR",
        }.get(k)
        if key:
            env[key] = str(base)
        if k == "flutter":
            bins.append(str(base / "bin/cache/dart-sdk/bin"))
        if k == "android":
            sdk = base.parents[1] if base.parent.name == "cmdline-tools" else base
            env.update(
                ANDROID_HOME=str(sdk),
                ANDROID_SDK_ROOT=str(sdk),
                ANDROID_USER_HOME=str(local / "android"),
                ANDROID_AVD_HOME=str(local / "avd"),
            )
            bins.append(str(sdk / "platform-tools"))
            for field, folder, prefix in [
                ("android_api", "platforms", "android-"),
                ("ndk", "ndk", ""),
                ("android_build_tools", "build-tools", ""),
            ]:
                if field in req:
                    component = prefix + str(req[field])
                    if not any((sdk / folder / (component + s)).is_dir() for s in ("", ".0")):
                        issues.append("missing " + folder + ";" + component)
    if mode != "system":
        for key, folder in {
            "GRADLE_USER_HOME": "gradle_user_home",
            "PUB_CACHE": "pub",
            "NUGET_PACKAGES": "nuget",
            "NPM_CONFIG_CACHE": "npm",
            "NPM_CONFIG_STORE_DIR": "pnpm_store",
            "PIP_CACHE_DIR": "pip_cache",
            "UV_CACHE_DIR": "uv",
            "GOMODCACHE": "go-mod",
            "CARGO_HOME": "cargo",
            "YARN_CACHE_FOLDER": "yarn",
        }.items():
            common = mode == "shared" or mode == "hybrid" and share.get(folder, True)
            env[key] = str((ctx.paths["cache"] if common else local / "cache") / folder)
    env["PATH"] = os.pathsep.join(dict.fromkeys(bins + [os.environ.get("PATH", "")]))
    return dict(
        requested=list(req),
        env=env,
        selected=selected,
        issues=issues,
        missing=missing,
        review=meta["review"],
        rule_files=meta["rule_files"],
        scripts=meta["scripts"],
    )


def shell(env, kind):
    lines = []
    for k, v in env.items():
        if "\n" in v or "\r" in v:
            raise ValueError("Invalid shell value")
        if kind == "powershell":
            lines.append("$env:" + k + " = '" + v.replace("'", "''") + "'")
        if kind == "cmd":
            if any(c in v for c in '"%!'):
                raise ValueError("Unsafe cmd expansion")
            lines.append(f'set "{k}={v}"')
        if kind == "bash":
            if k == "PATH":
                v = ":".join(
                    re.sub(r"^([A-Za-z]):", lambda m: "/" + m[1].lower(), s.replace("\\", "/"))
                    for s in v.split(";")
                    if s
                )
            lines.append("export " + k + "=" + shlex.quote(v))
    return "\n".join(lines)
