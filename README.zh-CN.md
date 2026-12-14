# Dev Env Manager

[English](README.md) · [使用指南](docs/zh-CN/guide.md) · [命令速查](references/commands.md) · [下载发行版](https://github.com/2CHariko/dev-env-manager/releases)

适用于 Windows 10/11 x64 的开发环境管理 CLI 和 Agent Skill。支持在工作区中共享 SDK、为项目选择版本、分析 NTFS 实际分配空间。变更命令默认预览。运行管理器只需要 Python 3.11+ 标准库。

## 快速开始

推荐使用 Node.js 24 和 npm 全局安装。下方命令选择三个客户端，可按需删减。安装过程从 GitHub 默认分支获取 Skill，运行时仍需要 Python 3.11+。

```powershell
npx skills add 2CHariko/dev-env-manager -g -s dev-env-manager -a codex claude-code opencode
npx skills list -g
```

重启客户端，试试“使用 dev-env-manager 检查当前项目的 SDK”。Skills CLI 1.10.1 为 Codex 和 OpenCode 共用 `~/.agents/skills/dev-env-manager`，并为 Claude Code 创建链接。用 `npx skills update dev-env-manager -g` 更新，或用 `npx skills remove dev-env-manager -g` 卸载。

从 1.0.x 迁移时，先检查新版的 `scripts/devenv.py --version`，再把旧的 `~/.codex/skills/dev-env-manager` 独立副本移到所有 skills 目录之外备份。保留工作区 .dev。请勿混用两种安装器管理同一目录。

## 离线安装与独立 CLI

从同一发行版下载 ZIP 和 SHA256SUMS.txt，用 `Get-FileHash .\dev-env-manager-v1.2.0.zip -Algorithm SHA256` 核对摘要。解压并在 dev-env-manager 目录打开 PowerShell。

```powershell
python scripts/skill.py install --apply
python scripts/devenv.py scan --workspace D:\Projects
python scripts/devenv.py init --workspace D:\Projects
python scripts/devenv.py init --workspace D:\Projects --apply
```

离线安装默认写入 `~/.agents/skills`，也可指定 `--target claude-code` 或 `--skills-dir <目录>`。更新或卸载时将 install 换为 update 或 uninstall，并保持目标一致。旧副本会备份。

独立 CLI 用户可在源码仓库的 Python 虚拟环境中运行 `python -m pip install .`。若 Visual Studio 已占用 devenv 命令，请直接运行 `python scripts/devenv.py`。

| 功能 | 支持范围 |
|---|---|
| 检测、安装、升级与版本选择 | Temurin JDK、Android 命令行工具、Flutter/Dart、Node、Python（uv）、Go、Rust（rustup）、.NET |
| Android 组件 | 通过 sdkmanager 管理平台、系统镜像、NDK、CMake 和构建工具 |
| 现有工具注册 | C++、MSVC、Qt、自定义工具 |
| 存储分析 | NTFS 分配空间、稀疏文件、硬链接、内容重复和离线 HTML |
| 恢复 | 配置备份、隔离暂存、环境清单及私有离线包 |

本项目以 MIT 协议发布。第三方 SDK 遵循各自的许可，不随 Skill 分发。请勿公开个人扫描报告及离线归档。
