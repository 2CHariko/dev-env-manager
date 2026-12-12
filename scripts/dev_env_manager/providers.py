"""Windows release metadata and isolated installations."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from .detect import EXE
from .storage import digest

SUPPORTED = ("java", "android", "flutter", "node", "python", "go", "rust", "dotnet")


def numeric(s):
    return tuple(map(int, re.findall(r"\d+", s)))


def match(v, request):
    if request in ("latest", "stable", "*", ""):
        return True
    if request.startswith((">", "<", "=", "!")):
        actual = (numeric(v.split("+")[0]) + (0, 0, 0, 0))[:4]
        for part in request.split(","):
            item = re.fullmatch(r"(>=|<=|!=|==|>|<)\s*(\d+(?:\.\d+){0,3})", part.strip())
            if not item:
                return False
            limit = (numeric(item[2]) + (0, 0, 0, 0))[:4]
            if not {
                ">=": actual >= limit,
                "<=": actual <= limit,
                "==": actual == limit,
                "!=": actual != limit,
                ">": actual > limit,
                "<": actual < limit,
            }[item[1]]:
                return False
        return True
    return v == request or v.startswith(request + ".") or v.startswith(request + "+")


def safe(s):
    if (
        not re.fullmatch(r"[a-zA-Z0-9][\w.+-]{0,110}", s)
        or s.endswith(".")
        or s.upper().split(".")[0] in ("CON", "PRN", "AUX", "NUL", "COM1", "LPT1")
    ):
        raise ValueError("Unsafe tool or version " + s)
    return s


def get(url, net):
    if net["offline"]:
        raise ValueError("Offline: provide a local bundle")
    if not url.startswith("https://"):
        raise ValueError("HTTPS required")
    proxy = net.get("proxy")
    op = urllib.request.build_opener(*([urllib.request.ProxyHandler({"https": proxy})] if proxy else []))
    r = op.open(urllib.request.Request(url, headers={"User-Agent": "dev-env-manager/1.0"}), timeout=90)
    if not r.url.startswith("https://"):
        r.close()
        raise ValueError("Insecure redirect")
    return r


def catalog(tool, ver, net):
    def raw(url):
        with get(url, net) as f:
            return f.read()

    def js(url):
        return json.loads(raw(url))

    def item(v, url="", checksum=""):
        return dict(tool=tool, version=safe(v), url=url, checksum=checksum.lower())

    rows = []
    if tool == "node":
        for x in js("https://nodejs.org/dist/index.json"):
            v = x["version"]
            if "-" not in v and "win-x64-zip" in x["files"]:
                rows.append(item(v[1:], f"https://nodejs.org/dist/{v}/node-{v}-win-x64.zip"))
    elif tool == "java":
        major = (
            numeric(ver)[0]
            if numeric(ver)
            else js("https://api.adoptium.net/v3/info/available_releases")["most_recent_lts"]
        )
        for x in js(
            f"https://api.adoptium.net/v3/assets/feature_releases/{major}/ga?architecture=x64&os=windows&image_type=jdk&jvm_impl=hotspot&page_size=50&vendor=eclipse"
        ):
            pkg = x["binaries"][0]["package"]
            rows.append(item(x["release_name"].removeprefix("jdk-"), pkg["link"], pkg["checksum"]))
    elif tool == "flutter":
        data = js("https://storage.googleapis.com/flutter_infra_release/releases/releases_windows.json")
        for x in data["releases"]:
            if x["channel"] == "stable" and x.get("dart_sdk_arch", "x64") == "x64" and x.get("sha256"):
                rows.append(item(x["version"], data["base_url"] + "/" + x["archive"], x["sha256"]))
    elif tool == "go":
        for x in js("https://go.dev/dl/?mode=json&include=all"):
            for f in x["files"]:
                if x["stable"] and f["filename"].endswith("windows-amd64.zip"):
                    rows.append(
                        item(x["version"][2:], "https://go.dev/dl/" + f["filename"], f["sha256"])
                    )
    elif tool == "dotnet":
        base = "https://dotnetcli.blob.core.windows.net/dotnet/release-metadata/"
        channels = js(base + "releases-index.json")["releases-index"]
        channel = next(
            x["channel-version"]
            for x in channels
            if x["support-phase"] != "preview"
            and (not numeric(ver) or numeric(x["channel-version"])[0] == numeric(ver)[0])
        )
        for x in js(base + channel + "/releases.json")["releases"]:
            for sdk in x.get("sdks", []):
                for f in sdk["files"]:
                    if f["rid"] == "win-x64" and f["url"].endswith(".zip") and "-" not in sdk["version"]:
                        rows.append(item(sdk["version"], f["url"], f["hash"]))
    elif tool == "android":
        base = "https://dl.google.com/android/repository/"
        for x in ET.fromstring(raw(base + "repository2-1.xml")).findall(".//remotePackage"):
            v = x.get("path", "").split(";")
            if v[0] != "cmdline-tools" or not re.fullmatch(r"[\d.]+", v[-1]):
                continue
            for a in x.findall("archives/archive"):
                if a.findtext("host-os") == "windows":
                    rows.append(
                        item(v[-1], base + a.findtext("complete/url"), a.findtext("complete/checksum"))
                    )
    elif tool == "rust":
        import tomllib

        base = "https://static.rust-lang.org/dist/"
        version = tomllib.loads(raw(base + "channel-rust-stable.toml").decode())["pkg"]["rust"][
            "version"
        ].split()[0]
        rows = [item(version)]
        if numeric(ver) and numeric(ver) != numeric(version)[: len(numeric(ver))]:
            v = ver if ver.count(".") == 2 else ver + ".0"
            if not re.fullmatch(r"\d+\.\d+\.\d+", v):
                raise ValueError("Specify a Rust release x.y.z")
            raw(base + "channel-rust-" + v + ".toml.sha256")
            rows.append(item(v))
    elif tool == "python":
        uv = shutil.which("uv.exe")
        if not uv:
            raise ValueError("Install uv first: winget install --id astral-sh.uv")
        data = subprocess.check_output(
            [uv, "python", "list", "--all-versions", "--only-downloads", "--output-format", "json"],
            text=True,
        )
        for x in json.loads(data):
            if re.fullmatch(r"cpython-\d+\.\d+\.\d+-windows-x86_64-none", x["key"]):
                rows.append(item(x["version"]))
    else:
        raise ValueError("Supported: " + ", ".join(SUPPORTED))
    return sorted(
        [r for r in rows if match(r["version"], ver)],
        key=lambda x: (numeric(x["version"].split("+")[0]), numeric(x["version"])),
        reverse=True,
    )


def resolve(tool, ver, net):
    items = catalog(tool, ver, net)
    if not items:
        raise ValueError("No matching release " + tool + " " + ver)
    r = items[0]
    if tool == "node":
        base, name = r["url"].rsplit("/", 1)
        with get(base + "/SHASUMS256.txt", net) as f:
            r["checksum"] = next(
                line.split()[0] for line in f.read().decode().splitlines() if line.split()[-1] == name
            )
    return r


def unpack(archive, target):
    with zipfile.ZipFile(archive) as z:
        if sum(i.file_size for i in z.infolist()) > shutil.disk_usage(target).free:
            raise ValueError("Insufficient disk space")
        for name in z.namelist():
            parts = name.replace("\\", "/").rstrip("/").split("/")
            if any(
                s in ("", ".", "..")
                or ":" in s
                or s.endswith((" ", "."))
                or s.upper().split(".")[0] in ("NUL", "CON", "AUX", "PRN")
                for s in parts
            ):
                raise ValueError("Invalid archive path " + name)
        z.extractall(target)


def fetch(r, folder, net):
    checksum = r["checksum"]
    if not re.fullmatch("[a-f0-9]{40}|[a-f0-9]{64}|[a-f0-9]{128}", checksum):
        raise ValueError("Missing digest")
    algo = {40: "sha1", 64: "sha256", 128: "sha512"}[len(checksum)]
    folder.mkdir(parents=True, exist_ok=True)
    dst = folder / (checksum + ".zip")
    if dst.exists():
        if digest(dst, algo) != checksum:
            raise ValueError("Bad cached checksum")
        return dst
    url = r["url"]
    if net.get("mirror", "official") != "official":
        if algo == "sha1":
            raise ValueError("Use official Android source")
        url = net["mirror"].rstrip("/") + "/" + url[8:]
    with (
        get(url, net) as src,
        tempfile.NamedTemporaryFile(dir=folder, delete=False, suffix=".partial") as f,
    ):
        shutil.copyfileobj(src, f)
    tmp = Path(f.name)
    if digest(tmp, algo) != checksum:
        raise ValueError("Checksum mismatch; quarantined " + tmp.name)
    tmp.rename(dst)
    return dst


def command(args, env=None, cwd=None):
    r = subprocess.run(
        args,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=1800,
    )
    if r.returncode:
        raise ValueError((r.stderr or r.stdout or str(args[0]))[-1600:])
    return (r.stdout + r.stderr).strip()


def install(r, target, paths, net):
    t = r["tool"]
    v = r["version"]
    if target.exists():
        raise ValueError("Destination exists")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as stage:
        tmp = Path(stage)
        if t == "python" and not r["checksum"]:
            if net["offline"]:
                raise ValueError("uv requires online restore")
            uv = shutil.which("uv.exe")
            if not uv:
                raise ValueError("winget install --id astral-sh.uv")
            command(
                [uv, "python", "install", v, "--install-dir", stage, "--no-bin", "--no-registry"],
                {**os.environ, "UV_CACHE_DIR": str(paths["cache"] / "uv")},
            )
            base = next(tmp.glob("cpython-" + v + "-*/python.exe")).parent.resolve()
        elif t == "rust" and not r["checksum"]:
            if net["offline"]:
                raise ValueError("rustup requires online restore")
            rustup = shutil.which("rustup.exe")
            if not rustup:
                raise ValueError("winget install --id Rustlang.Rustup")
            command(
                [
                    rustup,
                    "toolchain",
                    "install",
                    v + "-x86_64-pc-windows-msvc",
                    "--profile",
                    "minimal",
                    "--no-self-update",
                ],
                {**os.environ, "RUSTUP_HOME": stage, "CARGO_HOME": str(tmp / "cargo")},
            )
            base = next(tmp.glob("toolchains/*/bin/rustc.exe")).parents[1]
        else:
            file = fetch(r, paths["downloads"], net)
            unpack(file, tmp)
            base = (
                tmp
                if (tmp / EXE[t]).is_file()
                else next((p for p in tmp.iterdir() if (p / EXE[t]).is_file()), None)
            )
            if base is None:
                raise ValueError("Missing executable")
        if base == tmp:
            target.mkdir()
            for path in tmp.iterdir():
                path.rename(target / path.name)
        else:
            base.rename(target)
    exe = target / EXE[t]
    if t == "android":
        actual = (target / "source.properties").read_text()
    elif t == "flutter":
        actual = (
            json.loads((target / "bin/cache/flutter.version.json").read_text())["frameworkVersion"]
            if (target / "bin/cache/flutter.version.json").exists()
            else command([str(target / "bin/cache/dart-sdk/bin/dart.exe"), "--version"])
        )
        if "Dart SDK" in actual:
            return actual
    else:
        actual = command(
            [
                str(exe),
                {"java": "-version", "go": "version", "dotnet": "--list-sdks"}.get(t, "--version"),
            ],
            cwd=target,
        )
    if v.split("+")[0] not in actual:
        raise ValueError("Version mismatch: " + actual[:180])
    return actual[:180]


def components(home, packages, env):
    if not packages or any(
        not re.fullmatch(
            r"(?:platforms;android-[\d.]+|build-tools;[\d.]+|ndk;[\d.]+|platform-tools|emulator|cmake;[\d.]+|system-images;android-[\d.]+;[\w-]+;[\w-]+)",
            x,
        )
        for x in packages
    ):
        raise ValueError("Invalid Android package")
    sdk = home.parents[1]
    result = command(
        [str(home / "bin/sdkmanager.bat"), "--sdk_root=" + str(sdk), *packages], env, cwd=home
    )
    for pkg in packages:
        if not (sdk / Path(*pkg.split(";"))).is_dir():
            raise ValueError("Not installed. Check SDK licenses interactively. " + result[-300:])
    return result[-500:]
