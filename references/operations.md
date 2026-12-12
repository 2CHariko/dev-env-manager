# Operations / 操作

## Install

Use a normal user account. Install uv and rustup first for Python and Rust. For Android, configure a compatible JDK, install android, then substitute the exact installed command-line tools revision in the example. Inspect API-level requirements and accept SDK licenses interactively only if you agree.

```powershell
devenv install android --apply
devenv list
devenv install android 24.0 --component 'platforms;android-35' --component 'build-tools;35.0.0'
```

Command-line tools are versioned. Component installation calls sdkmanager directly. Changes by third-party package managers to shared SDK components cannot be rolled back by this CLI. Use the Android SDK manager for component removal. Do not share AVDs. Updates install a version side by side. Review pins before switching. Keep the original until your build succeeds.

Android 组件通过 sdkmanager 安装，须先自行确认许可。组件移除使用官方管理器。外部管理器修改的组件不会随本工具回滚。先检查旧项目的版本锁，再切换新版本。

## Android license preflight / Android 许可预检

Use the installed command-line tools version from `list`. A read-only `licenses` check or an install preview queries Google's stable catalog, follows declared dependencies and compares grouped license fingerprints against the selected SDK's local receipts. SDK Manager remains authoritative. Offline checks are unavailable. Use the same workspace and project for all steps.

使用 `list` 显示的命令行工具版本，下面的 24.0 仅作示例。可重复指定 --component。只读预检查阅 Google 稳定版索引，合并依赖及相同协议并检查当前 SDK 的本地记录。需要联网，最终以官方 SDK Manager 为准。

```powershell
devenv licenses android 24.0 --component platform-tools --component 'platforms;android-35' --json
devenv install android 24.0 --component platform-tools --component 'platforms;android-35' --save-plan android.json
devenv apply android.json --json
```

Exit 3 means license review required, 4 means unresolved components. An install preview itself returns success with the status in `licenses`. No component installation starts while blocked. A human can resume a reviewed, authorized plan in a real terminal:

```powershell
devenv apply android.json --review-licenses
```

Only run this last command if blocked on consent. It opens Google's interactive `sdkmanager --licenses` for a managed SDK, rechecks the requested receipts and continues installation when ready. Google can also offer unrelated terms. Read each and decline any you do not agree to. No piped answers or JSON mode. Alternatively, review separately using the returned review_command argument array and retry the original plan. Changed requirements invalidate saved plans.

许可检查或执行时退出码 3 表示待确认，4 表示组件无法解析。安装预览本身返回成功，状态见 licenses 字段。只有遇到待确认时才在本人终端运行最后一条命令。官方界面可能列出其他协议，请逐项阅读并自行选择。复检通过后自动继续原任务。也可单独使用返回的 review_command 参数数组完成确认，再由 Agent 重试已授权的计划。许可要求变更后需重新预览。

## Migrate

```powershell
devenv migrate java 21.0.5 --project .\demo --source .\demo\jdk --verify '["java","-version"]'
```

Substitute a real build check, inspect project rules, then repeat with --apply. Use --reviewed only after checking all restrictions. Migration copies a tool tree, hashes files, preserves the original and backs up changed settings. It refuses linked trees. Explicitly adapt hardcoded wrappers first. For Android use the command-line tools directory as the source and install required platform components separately. A migrated copy remains reference-only. Reported source version is supplied by the operator. Check the verification output.

迁移前先预览。工具根目录须位于项目内，验证命令使用 JSON 参数数组。核对版本并替换为项目构建检查。固定路径脚本须先调整。迁移不会清除原始环境。Android 示例适用命令行工具层，其他组件单独安装。仅在完成规则复核后使用 --reviewed。

## Recovery

Run history then rollback ID to inspect undo steps. Add --apply to restore backed up files and references. Rollback stops on changed files. For a crash review pending journals in the private user operations directory. SQLite may already have reverted an uncommitted transaction. Recheck paths before recovery. Keep private backups of persistent data. Quarantine is a rename into .dem-quarantine on the same volume. Space is released only after manually purging reviewed quarantine contents.

clean considers aged archive cache files and partial downloads. Explicit project targets include build, target, out/build, .dart_tool, node_modules and __pycache__. Review the entire target including local exceptions before --reviewed --apply. Linked or possibly sensitive project trees are refused. No permanent purge command is included.

使用 history 和 rollback ID 预览恢复。变更后如文件被再次修改，将停止回滚。崩溃时检查用户目录 operations 下的 pending 日志。清理只暂存到同卷 .dem-quarantine，手动清空才释放空间。构建目录需明确指定，确认可重建并检查项目规则。不要清除签名文件、数据库或运行状态。

## Export

Use export --bundle --output private.zip --apply for a private offline pack. Only export where licensing permits. Restore using restore private.zip --trusted-bundle --offline --apply in a fresh initialized workspace. Verify provenance and SHA-256 independently. To recreate locks and sharing settings add --restore-projects after placing projects under matching relative directories. Native Python and Rust runtimes must match their installation fingerprints. Other providers use cached distribution archives. External registrations and Android components require separate local setup.

离线包仅限有权复制的环境，不能作为公开发行附件。外部注册工具及 Android 组件需在新电脑重新配置。恢复前自行核验来源和 SHA-256。--restore-projects 会更新项目锁和共享配置，请先按原相对路径放置项目。
