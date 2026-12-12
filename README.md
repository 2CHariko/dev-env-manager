# Dev Env Manager

[简体中文](README.zh-CN.md) · [Windows guide](docs/en/guide.md) · [Command reference](references/commands.md) · [Releases](https://github.com/2CHariko/dev-env-manager/releases)

A Windows x64 CLI and Agent Skill for sharing SDKs, pinning tools per project and measuring actual NTFS allocation. Management commands preview changes by default. The runtime uses Python 3.11+ and its standard library.

## Quick start

For a global install use Node.js 24 with npm. Keep only the clients you use in the command below. This tracks the default GitHub branch. The skill runs on Python 3.11+.

```powershell
npx skills add 2CHariko/dev-env-manager -g -s dev-env-manager -a codex claude-code opencode
npx skills list -g
```

Restart your client and ask “Use dev-env-manager to check this project's SDKs.” Skills CLI 1.10.1 shares `~/.agents/skills/dev-env-manager` between Codex and OpenCode and links Claude Code to it. Run `npx skills update dev-env-manager -g` to update or `npx skills remove dev-env-manager -g` to uninstall.

Upgrading from 1.0.x? Check the new copy with `python scripts/devenv.py --version`, then move the old standalone `~/.codex/skills/dev-env-manager` outside all skills directories as a backup. Keep workspace .dev intact. Use only one installer per target directory.

## Offline installation and standalone CLI

Download the Skill ZIP and SHA256SUMS.txt from the same release. Compare the digest with `Get-FileHash .\dev-env-manager-v1.1.0.zip -Algorithm SHA256`. Extract it and open PowerShell in the extracted dev-env-manager folder.

```powershell
python scripts/skill.py install --apply
python scripts/devenv.py scan --workspace D:\Projects
python scripts/devenv.py init --workspace D:\Projects
python scripts/devenv.py init --workspace D:\Projects --apply
```

Offline installation defaults to `~/.agents/skills`. Optionally pass `--target claude-code` or `--skills-dir <directory>`. To update or remove an offline copy replace install with update or uninstall and use the same target. Both operations back up the previous copy.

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
