"""Android SDK license preflight. Only sdkmanager can record consent."""

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

from . import config, providers
from .core import check, signature
from .environment import choose

BASE = "https://dl.google.com/android/repository/"
PACKAGE = re.compile(
    r"(?:platforms;android-[\d.]+|build-tools;[\d.]+|ndk;[\d.]+|platform-tools|emulator|cmake;[\d.]+|system-images;android-[\d.]+;[\w-]+;[\w-]+)"
)


def validate(packages):
    if not packages or any(
        not PACKAGE.fullmatch(p) or any(x in (".", "..") for x in p.split(";")) for p in packages
    ):
        raise ValueError("Invalid Android package")
    return list(dict.fromkeys(packages))


def fingerprint(text):
    # Android repository XML wraps lines inside paragraphs. SDK receipts use SHA-1.
    normalized = re.sub(r"(?<!\n)\n(?!\n)", " ", re.sub(" +", " ", text.strip()))
    return hashlib.sha1(normalized.encode(), usedforsecurity=False).hexdigest()


def source(package):
    if package.startswith("system-images;"):
        tag = package.split(";")[2]
        folder = "android" if tag == "default" else tag
        return f"sys-img/{folder}/sys-img2-3.xml"
    return "repository2-3.xml"


def requirements(packages, net):
    catalogs = {}
    licenses = {}
    unknown = []
    queue = validate(packages)
    seen = set()
    while queue:
        package = queue.pop(0)
        if package in seen:
            continue
        seen.add(package)
        if not PACKAGE.fullmatch(package):
            unknown.append(package)
            continue
        file = source(package)
        if file not in catalogs:
            with providers.get(BASE + file, net) as response:
                catalogs[file] = ET.parse(response).getroot()
        root = catalogs[file]
        candidates = [
            p
            for p in root.findall("remotePackage")
            if p.get("path") == package
            and (p.find("channelRef") is None or p.find("channelRef").get("ref") == "channel-0")
        ]
        if not candidates:
            unknown.append(package)
            continue
        for candidate in candidates:
            queue.extend(d.get("path", "") for d in candidate.findall("dependencies/dependency"))
            for ref in candidate.findall("uses-license"):
                name = providers.safe(ref.attrib["ref"])
                terms = next((x.text for x in root.findall("license") if x.get("id") == name), None)
                if not terms:
                    unknown.append(package)
                    continue
                key = (name, fingerprint(terms))
                affected = licenses.setdefault(key, [])
                if package not in affected:
                    affected.append(package)
    return [dict(id=k[0], digest=k[1], packages=v) for k, v in sorted(licenses.items())], sorted(
        set(unknown)
    )


def status(plan):
    sdk = Path(plan["sdk"]["path"]).parents[1]
    pending = []
    accepted = []
    for item in plan["requirements"]:
        path = check(sdk / "licenses" / providers.safe(item["id"]))
        receipts = path.read_text(encoding="utf-8-sig").split() if path.is_file() else []
        (accepted if item["digest"] in receipts else pending).append(item)
    state = "unresolved" if plan["unresolved"] else "license_required" if pending else "ready"
    return dict(
        status=state,
        sdk_root=str(sdk),
        accepted=accepted,
        pending=pending,
        unresolved=plan["unresolved"],
    )


def preflight(c, plan, interactive):
    info = status(plan)
    if info["status"] == "ready":
        return info
    home = check(Path(plan["sdk"]["path"]))
    info["review_command"] = [
        str(home / "bin/sdkmanager.bat"),
        "--sdk_root=" + str(home.parents[1]),
        "--licenses",
    ]
    if not interactive or info["unresolved"]:
        return info
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError("Open a human-operated terminal for --review-licenses. No piped acceptance.")
    sdk = plan["sdk"]
    marker = config.read_json(c.internal / "owned" / signature(str(home)))
    if (
        not sdk["managed"]
        or not sdk.get("owner")
        or marker.get("id") != sdk["owner"]
        or marker.get("path") != str(home)
    ):
        raise ValueError("Interactive review requires a managed SDK")
    check(home / "bin/sdkmanager.bat")
    env = {
        **os.environ,
        **choose(c, c.rows())["env"],
        "ANDROID_HOME": str(home.parents[1]),
        "ANDROID_SDK_ROOT": str(home.parents[1]),
    }
    # Legacy Windows console code pages may not represent the SDK path.
    encoding = sys.stdout.encoding or "utf-8"
    display_path = str(home.parents[1]).encode(encoding, "backslashreplace").decode(encoding)
    print(
        "SDK:",
        display_path,
        "\nPending for this request:",
        ", ".join(x["id"] for x in info["pending"]),
    )
    print("sdkmanager may offer other licenses. Read each and decline any you do not want.", flush=True)
    subprocess.run(info["review_command"], cwd=home, env=env, check=True)
    refreshed = status(plan)
    if refreshed["pending"]:
        refreshed["review_command"] = info["review_command"]
    return refreshed
