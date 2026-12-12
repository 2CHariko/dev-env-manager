# Dev Env Manager

[简体中文](README.zh-CN.md) · [Windows guide](docs/en/guide.md) · [Command reference](references/commands.md) · [Releases](https://github.com/2CHariko/dev-env-manager/releases)

A Windows x64 CLI and Codex Skill for sharing SDKs, pinning tools per project and measuring actual NTFS allocation. Management commands preview changes by default. The runtime uses Python 3.11+ and its standard library.

## Quick start

New in 1.0.1 · [Android license preflight and resumable installs](references/operations.md#android-license-preflight--android-许可预检). Agents receive structured pending terms before installing components. Only a human can review terms interactively.

Download the Skill ZIP and SHA256SUMS.txt from the same release. Compare the digest with `Get-FileHash .\dev-env-manager-v1.0.1.zip -Algorithm SHA256`. Extract it and open PowerShell in the extracted dev-env-manager folder.

```powershell
python scripts/skill.py install --apply
python scripts/devenv.py scan --workspace D:\Projects
python scripts/devenv.py init --workspace D:\Projects
python scripts/devenv.py init --workspace D:\Projects --apply
```

Restart Codex for discovery. Try “Use $dev-env-manager to review my SDKs and preview a migration.” Update or uninstall with `python scripts/skill.py update --apply` or `uninstall --apply`. Both retain a backup. They leave managed workspaces in place.

For standalone use from a source checkout run `python -m pip install .` inside a virtual environment. Use `python scripts/devenv.py` directly if Visual Studio already owns the devenv command.

| Capability | Tools |
|---|---|
| Discovery, versioned install, update and selection | Java (Temurin), Android command-line tools, Flutter/Dart, Node, Python via uv, Go, Rust via rustup, .NET |
| Android components via sdkmanager | SDK platforms and images, NDK, CMake, build and platform tools |
| Existing installs | C++, MSVC, Qt, custom tools |
| Audit | NTFS allocation, sparse files, hard links, duplicate hashes, offline HTML |
| Recovery | Local backups, reversible quarantine, manifests and private offline bundles |

Read [configuration](references/configuration.md) and [operations](references/operations.md) before applying changes. Third-party tools have their own terms. The MIT license applies to this project. No SDK binaries ship in the release.

[Contribute](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changes](CHANGELOG.md)
