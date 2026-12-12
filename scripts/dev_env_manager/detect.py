import json
import os
import re
import shutil
import stat
from pathlib import Path

EXE = {
    "java": "bin/java.exe",
    "node": "node.exe",
    "flutter": "bin/flutter.bat",
    "python": "python.exe",
    "go": "bin/go.exe",
    "dotnet": "dotnet.exe",
    "rust": "bin/rustc.exe",
    "android": "bin/sdkmanager.bat",
    "qt": "bin/qmake.exe",
    "msvc": "cl.exe",
    "ndk": "ndk-build.cmd",
    "ghidra": "ghidraRun.bat",
}
SKIP = set(
    ".git .dev .dev-local .dem-quarantine node_modules build dist out target .venv venv .cache __pycache__ .gradle .dart_tool artifacts vendor .next .pnpm .nuxt .yarn .idea outputs .vs .pub-cache".split()
)
TOOLS = set("toolchain .tools .local .local-env tools".split())
RULE_FILES = (
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    ".claude/CLAUDE.md",
    ".github/copilot-instructions.md",
)


def rules(p, root=None):
    root = root or p
    if not p.is_relative_to(root):
        raise ValueError("Project outside workspace")
    current = p
    while True:
        for name in RULE_FILES:
            path = current / name
            if path.is_file() and not link(path.parent) and not link(path):
                yield path
        if current == root:
            break
        current = current.parent


def text(p):
    try:
        with p.open("r", encoding="utf-8-sig", errors="replace") as f:
            return f.read(256000)
    except OSError:
        return ""


def link(p):
    return bool(p.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def subdirs(base, names, skip):
    keep = []
    for n in names:
        try:
            if n.lower() not in skip and not link(Path(base, n)):
                keep.append(n)
        except OSError:
            pass
    names[:] = sorted(keep)


def local_tools(p):
    rows = []
    for base, dirs, files in os.walk(p):
        path = Path(base)
        subdirs(
            path,
            dirs,
            SKIP
            | {
                "downloads",
                "src",
                "lib",
                "bin",
                "tmp",
                "worktrees",
                "projects",
                "data",
                "samples",
                "docs",
                "test",
                "tests",
            },
        )
        if len(path.relative_to(p).parts) >= 4:
            dirs.clear()
        if path == p:
            dirs[:] = [n for n in dirs if n.lower() in TOOLS | {"sdk", "android-sdk", "jdk"}]
            continue
        if path.name in ("gradle-home", "gradle-user-home", "pub-cache"):
            rows.append(dict(tool="cache", path=str(path), version=path.name))
            dirs.clear()
            continue
        if "platforms" in dirs or "build-tools" in dirs:
            dirs.clear()
            for kind in ["platforms", "build-tools", "ndk", "cmdline-tools", "system-images"]:
                group = path / kind
                if group.is_dir() and not link(group):
                    for member in group.iterdir():
                        if member.is_dir() and not link(member):
                            ver = re.search(
                                r"Pkg.Revision\s*=\s*([^\n]+)", text(member / "source.properties")
                            )
                            rows.append(
                                dict(tool=kind, path=str(member), version=ver[1] if ver else member.name)
                            )
            rows.append(dict(tool="android-sdk", path=str(path), version="multi"))
            continue
        for tool, exe in EXE.items():
            if (path / exe).is_file():
                version = path.name
                if tool == "java":
                    v = re.search('JAVA_VERSION="([^"]+)', text(path / "release"))
                    version = v[1] if v else version
                if tool == "go":
                    version = (text(path / "VERSION").splitlines() or [version])[0]
                if tool == "flutter":
                    try:
                        version = json.loads(text(path / "bin/cache/flutter.version.json"))[
                            "frameworkVersion"
                        ]
                    except (KeyError, ValueError):
                        pass
                rows.append(dict(tool=tool, path=str(path), version=version))
                dirs.clear()
                break
    return rows


def inspect(p, root=None):
    types = set()
    req = {}
    review = []
    signals = []
    files = {i.name for i in p.iterdir() if not i.is_dir() and not link(i)}
    for f, t in {
        "pom.xml": "maven",
        "package.json": "node",
        "pnpm-lock.yaml": "pnpm",
        "yarn.lock": "yarn",
        "package-lock.json": "npm",
        "pyproject.toml": "python",
        "uv.lock": "uv",
        "poetry.lock": "poetry",
        "requirements.txt": "python",
        "go.mod": "go",
        "Cargo.toml": "rust",
        "CMakeLists.txt": "cmake",
        "CMakePresets.json": "cmake",
        "global.json": "dotnet",
        "settings.gradle": "gradle",
        "settings.gradle.kts": "gradle",
        "gradlew.bat": "gradle",
        "pubspec.yaml": "dart",
        "AndroidManifest.xml": "android",
        "pnpm-workspace.yaml": "monorepo",
    }.items():
        if f in files:
            types.add(t)
    for f in files:
        ext = Path(f).suffix
        t = {
            ".csproj": "dotnet",
            ".sln": "visual-studio",
            ".vcxproj": "msvc",
            ".pro": "qt",
            ".kt": "kotlin",
            ".java": "java",
        }.get(ext)
        if t:
            types.add(t)
        if ext in (".ps1", ".bat", ".sh") and re.search(
            "JAVA_HOME|ANDROID_HOME|toolchain|GRADLE_USER_HOME", text(p / f), re.I
        ):
            signals.append(f)
    if (p / ".venv/pyvenv.cfg").is_file():
        types.add("venv")
    if "pubspec.yaml" in files and "flutter:" in text(p / "pubspec.yaml"):
        types.add("flutter")
    if "CMakeLists.txt" in files and "Qt" in text(p / "CMakeLists.txt"):
        types.add("qt")
    for name in (
        "build.gradle",
        "build.gradle.kts",
        "app/build.gradle",
        "app/build.gradle.kts",
        "android/app/build.gradle.kts",
    ):
        body = text(p / name)
        if not body:
            continue
        types.add("gradle")
        if "kotlin" in body:
            types.add("kotlin")
        if "com.android." in body or "compileSdk" in body:
            types.add("android")
            for k, pat in [
                (
                    "android_api",
                    r"compileSdk(?:Version)?\s*(?:\{\s*version\s*=\s*release\(|[= (]*)(\d+)",
                ),
                ("ndk", r'ndkVersion\s*=?\s*["\x27]([\d.]+)'),
            ]:
                m = re.search(pat, body)
                if m:
                    req[k] = m[1]
                elif ("compileSdk" if k == "android_api" else "ndkVersion") in body:
                    review.append("dynamic " + k)
    for f, k, pattern in [
        ("go.mod", "go", r"(?m)^go ([\d.]+)"),
        (".node-version", "node", r"v?([\d.]+)"),
        (".nvmrc", "node", r"v?([\d.]+)"),
        (".python-version", "python", r"([\d.]+)"),
        (".java-version", "java", r"([\d.]+)"),
        ("global.json", "dotnet", r'"version"\s*:\s*"([^"]+)'),
        ("rust-toolchain.toml", "rust", r'channel\s*=\s*"([^"]+)'),
        ("gradle/wrapper/gradle-wrapper.properties", "gradle", r"gradle-([\d.]+)-"),
        ("pyproject.toml", "python", r'requires-python\s*=\s*"([^"]+)'),
        ("package.json", "node", r'"node"\s*:\s*"([^"]+)'),
    ]:
        if f.split("/")[0] in files or "/" in f:
            m = re.search(pattern, text(p / f))
            if m:
                req.setdefault(k, m[1])
    for line in text(p / ".tool-versions").splitlines():
        parts = line.split()
        if len(parts) >= 2:
            req[{"nodejs": "node", "golang": "go"}.get(parts[0], parts[0])] = parts[1]
    sources = []
    for file in rules(p, root):
        name = file.relative_to(root or p).as_posix()
        sources.append(name)
        for line in text(file).splitlines():
            if re.search(
                r"工具链|缓存|隔离|清理|开发环境|工具目录|toolchain|cache|SDK|\.local|protect|isolat|do not delete",
                line,
                re.I,
            ):
                review.append(f"{name}: {line[:200]}")
    return dict(
        path=str(p),
        types=sorted(types),
        requires=req,
        review=review,
        scripts=signals,
        rule_files=sources,
    )


def inventory(root, exclude=()):
    projects = []
    tools = []
    errors = []
    for base, dirs, files in os.walk(root, onerror=lambda e: errors.append(str(e))):
        p = Path(base)
        subdirs(p, dirs, SKIP | TOOLS | set(exclude))
        if p.parent == root or p == root:
            try:
                tools.extend(local_tools(p))
            except OSError as e:
                errors.append(str(e))
        if p.parent != root and not any(
            f.endswith((".gradle", ".kts", ".sln", ".csproj", ".vcxproj", ".pro"))
            or f
            in (
                "package.json",
                "pubspec.yaml",
                "Cargo.toml",
                "go.mod",
                "pyproject.toml",
                "requirements.txt",
                "CMakeLists.txt",
                "pom.xml",
                *RULE_FILES,
                ".dev-env.toml",
                "global.json",
                ".tool-versions",
            )
            for f in files
        ):
            continue
        try:
            projects.append(inspect(p, root))
        except OSError as e:
            errors.append(str(e))
    return dict(
        projects=projects,
        tools=tools,
        errors=errors,
        system={k: shutil.which(Path(v).name) for k, v in EXE.items()},
    )
