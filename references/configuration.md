# Configuration / 配置

Inspect the [default TOML](../assets/configs/workspace.toml) and [project example](../assets/configs/project.toml). Precedence is defaults, user config in ~/.dev-env-manager/config.toml, workspace .dev/config.toml, project .dev-env.toml, CLI --set. Use DEVENV_HOME for an alternate user state directory. config shows explicit field origins. config set writes workspace TOML and may reformat it. Keep comments separately.

依次加载内置、用户、工作区、项目、临时配置。项目不能改写路径、网络、清理或信任策略。工作区路径以 .dev 为基准，可写绝对路径，支持 ${workspace}、${project}、${home}。使用专用空目录，不要指向含个人数据的文件夹。不同工作区分别维护数据库和所有权，不要让多个数据库共同写入同一个工具目录。

- shared shares eligible caches and tools. isolated selects project-local installs under .dev-local. hybrid follows sharing flags. system prefers unpinned tools on PATH and refuses managed installs. Project .venv and node_modules always stay independent.
- Use [requires] for explicit project versions, [versions] for defaults. Explicit requirements override project locks, which override defaults and static discovery. Numeric prefixes match releases. Review dynamic constraints manually.
- Configure workspace.exclude with lowercase folder names. Set network.mirror to an HTTPS prefix mirroring host/path for archive downloads. Official metadata is still used. network.proxy covers Python HTTP requests. External managers use their own proxy configuration.
- Automatic installs require workspace trust --apply, policy.auto_install=true and run --auto with pinned numeric versions. Revoke with workspace untrust --apply. Updates and cleanup always require explicit application.

shared 共享兼容缓存；isolated 将工具安装到项目 .dev-local；hybrid 按共享开关选择；system 优先使用系统工具。项目要求优先于锁定版本和默认版本。动态范围请手动复核。自动安装仅在用户信任、策略开启且命令带 --auto 时可用。禁用自动更新、自动删除和永久 PATH 变更。

```toml
[custom_tools.media]
type = "portable"
version = "custom"
path = "${tools}/media"
executable = "bin/media.exe"
add_to_path = ["bin"]
version_args = ["--version"]
managed = false
```

Custom entries are reference-only. version_args describes the manual verification command. Scanning never executes it. 自定义工具只引用现有文件，扫描不会运行版本命令。
