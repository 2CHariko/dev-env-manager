import json
import os
import re
import tomllib
from pathlib import Path

HOME = Path(os.environ.get("DEVENV_HOME", Path.home() / ".dev-env-manager")).absolute()
DEFAULT = """schema_version = 1
[workspace]
name = ""
mode = "hybrid"
exclude = []
[paths]
sdk = "sdk"
tools = "tools"
cache = "cache"
downloads = "downloads"
backups = "backups"
temp = "temp"
[policy]
prefer_shared_sdk = true
prefer_existing_installation = true
allow_system_tools = true
modify_system_path = false
auto_install = false
auto_update = false
auto_clean = false
[versions]
[requires]
[sharing]
android_sdk = true
jdk = true
flutter = true
pnpm_store = true
pip_cache = true
gradle_user_home = false
python_venv = false
node_modules = false
[storage]
warning_threshold_gib = 200
cache_limit_gib = 50
unused_days = 90
download_retention_days = 30
[network]
offline = false
mirror = "official"
proxy = ""
verify_checksum = true
[cleanup]
preview = true
protect_active_versions = true
protect_project_data = true
[custom_tools]
"""


def read_json(p):
    return json.loads(p.read_text(encoding="utf-8-sig")) if p.is_file() else {}


def read(p):
    return tomllib.loads(p.read_text(encoding="utf-8-sig")) if p.is_file() else {}


def state():
    return read_json(HOME / "workspaces.json")


def same_path(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def global_dev_path():
    raw = os.environ.get("DEVENV_GLOBAL_DEV") or state().get("global_dev")
    return Path(raw).resolve() if raw else None


def resolve(w, p, use_global=False, allow_global=True):
    if w and use_global:
        raise ValueError("Cannot combine --workspace and --global")
    proj = Path(p or ".").resolve(strict=True)
    if not proj.is_dir():
        raise ValueError("Project outside workspace")
    gdev = global_dev_path()
    if use_global:
        if gdev is None:
            raise ValueError("Global .dev is not configured. Run global init or global use first.")
        return proj, proj, gdev, "global"
    if w:
        root = Path(w).resolve(strict=True)
        if not p and not proj.is_relative_to(root):
            proj = root
        if not root.is_dir() or not proj.is_dir() or not proj.is_relative_to(root):
            raise ValueError("Project outside workspace")
        return root, proj, root / ".dev", "workspace"
    hit = next((x for x in [proj, *proj.parents] if (x / ".dev/config.toml").is_file()), None)
    if hit is not None:
        return hit, proj, hit / ".dev", "workspace"
    if gdev is not None:
        if allow_global:
            return proj, proj, gdev, "global"
        return proj, proj, proj / ".dev", "workspace"
    root = Path(state().get("active", proj)).resolve(strict=True)
    if not p and not proj.is_relative_to(root):
        proj = root
    if not root.is_dir() or not proj.is_dir() or not proj.is_relative_to(root):
        raise ValueError("Project outside workspace")
    return root, proj, root / ".dev", "workspace"


def locate(w, p):
    root, proj, _, _ = resolve(w, p)
    return root, proj


def merge(dst, src, orig, name, prefix=""):
    for k, v in src.items():
        key = prefix + k
        if prefix == "" and k not in dst:
            raise ValueError("Unknown section " + k)
        if (
            k not in dst
            and prefix not in ("requires.", "versions.", "sharing.")
            and not prefix.startswith("custom_tools.")
        ):
            raise ValueError("Unknown field " + key)
        if k in dst and type(dst[k]) != type(v):
            raise ValueError("Type mismatch " + key)
        if isinstance(v, dict):
            merge(dst.setdefault(k, {}), v, orig, name, key + ".")
        else:
            dst[k] = v
            orig[key] = name


def override(s):
    k, v = s.split("=", 1)
    if not re.fullmatch(r"[\w.-]+", k):
        raise ValueError("Bad key")
    try:
        val = tomllib.loads("x=" + v)["x"]
    except tomllib.TOMLDecodeError:
        val = v
    if k.startswith(("versions.", "requires.")):
        val = str(val)
    return tomllib.loads(k + "=" + encode(val))


def encode(v):
    return json.dumps(v, ensure_ascii=False)


def dump(obj):
    lines = []

    def visit(d, prefix):
        if prefix:
            lines.append("[" + ".".join(encode(k) for k in prefix) + "]")
        for k, v in d.items():
            if not isinstance(v, dict):
                lines.append(encode(k) + " = " + encode(v))
        for k, v in d.items():
            if isinstance(v, dict):
                visit(v, prefix + [k])

    visit(obj, [])
    return "\n".join(lines) + "\n"


def load(root, proj, sets=(), dev=None):
    dev = dev or (root / ".dev")
    cfg = tomllib.loads(DEFAULT)
    orig = {}
    gdev = global_dev_path()
    sources = [(HOME / "config.toml", False)]
    if gdev is not None and not same_path(gdev, dev):
        sources.append((gdev / "config.toml", True))
    sources.append((dev / "config.toml", False))
    sources.append((proj / ".dev-env.toml", False))
    seen = set()
    for path, inherited_global in sources:
        norm = os.path.normcase(os.path.abspath(path))
        if norm in seen:
            continue
        seen.add(norm)
        extra = read(path)
        if inherited_global and "paths" in extra:
            extra = {k: v for k, v in extra.items() if k != "paths"}
        if path.name == ".dev-env.toml" and set(extra) & {"paths", "network", "policy", "cleanup"}:
            raise ValueError("Project cannot change host policy")
        merge(cfg, extra, orig, str(path))
    for spec in sets:
        merge(cfg, override(spec), orig, "cli")
    if cfg["schema_version"] != 1 or cfg["workspace"]["mode"] not in (
        "isolated",
        "shared",
        "hybrid",
        "system",
    ):
        raise ValueError("Unsupported schema or mode")
    if (
        any(cfg["policy"][k] for k in ("modify_system_path", "auto_update", "auto_clean"))
        or not all(cfg["cleanup"].values())
        or not cfg["network"]["verify_checksum"]
    ):
        raise ValueError("Unsafe policy disabled in v1")
    if any(cfg["sharing"][k] for k in ("node_modules", "python_venv")):
        raise ValueError("Dependencies remain project local")
    for k, v in cfg["custom_tools"].items():
        if (
            not isinstance(v, dict)
            or set(v)
            - set("path executable version type add_to_path version_args managed enabled".split())
            or v.get("managed")
            or not v.get("path")
            or not v.get("executable")
        ):
            raise ValueError("Invalid custom tool " + k)
    if any(type(v) != bool for v in cfg["sharing"].values()):
        raise ValueError("Invalid sharing flag")
    if not all(isinstance(x, str) for x in cfg["workspace"]["exclude"]) or not all(
        n >= 0 for n in cfg["storage"].values()
    ):
        raise ValueError("Invalid limits or exclusions")
    return cfg, orig


def expand(s, variables):
    return re.sub(r"\$\{(\w+)\}", lambda m: str(variables[m[1]]), s)


def paths(root, proj, cfg, dev=None):
    dev = dev or (root / ".dev")
    variables = {"workspace": root, "project": proj, "home": Path.home(), "dev": dev}
    result = {}
    for key, value in cfg["paths"].items():
        p = (dev / expand(value, variables)).absolute()
        if p == p.parent or p in (root, proj, Path.home(), dev):
            raise ValueError("Invalid tool directory " + str(p))
        result[key] = p
    return result
