# Dev Env Manager

[English](README.md) · [使用指南](docs/zh-CN/guide.md) · [命令速查](references/commands.md) · [下载发行版](https://github.com/2CHariko/dev-env-manager/releases)

适用于 Windows 10/11 x64 的开发环境管理 CLI 和 Codex Skill。支持在工作区中共享 SDK、为项目选择版本、分析 NTFS 实际分配空间。变更命令默认预览。运行管理器只需要 Python 3.11+ 标准库。

## 快速开始

1.0.1 新增 [Android 许可预检与续装](references/operations.md)。Agent 可在安装前合并待确认清单，用户在终端逐项选择后自动续装。

从同一发行版下载 ZIP 和 SHA256SUMS.txt，用 `Get-FileHash .\dev-env-manager-v1.0.1.zip -Algorithm SHA256` 核对摘要。解压并在 dev-env-manager 目录打开 PowerShell。

```powershell
python scripts/skill.py install --apply
python scripts/devenv.py scan --workspace D:\Projects
python scripts/devenv.py init --workspace D:\Projects
python scripts/devenv.py init --workspace D:\Projects --apply
```

重新启动 Codex 后，可以说“使用 $dev-env-manager 检查我的开发环境并预览迁移”。运行 `python scripts/skill.py update --apply` 更新，或将 update 换成 uninstall 卸载。两种操作均保留备份和工作区。

独立 CLI 用户可在源码仓库的 Python 虚拟环境中运行 `python -m pip install .`。若 Visual Studio 已占用 devenv 命令，请直接运行 `python scripts/devenv.py`。

| 功能 | 支持范围 |
|---|---|
| 检测、安装、升级与版本选择 | Temurin JDK、Android 命令行工具、Flutter/Dart、Node、Python（uv）、Go、Rust（rustup）、.NET |
| Android 组件 | 通过 sdkmanager 管理平台、系统镜像、NDK、CMake 和构建工具 |
| 现有工具注册 | C++、MSVC、Qt、自定义工具 |
| 存储分析 | NTFS 分配空间、稀疏文件、硬链接、内容重复和离线 HTML |
| 恢复 | 配置备份、隔离暂存、环境清单及私有离线包 |

本项目以 MIT 协议发布。第三方 SDK 遵循各自的许可，不随 Skill 分发。请勿公开个人扫描报告及离线归档。
