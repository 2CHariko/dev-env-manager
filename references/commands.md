# CLI reference / 命令速查

Use devenv after installing from source or substitute python scripts/devenv.py. Paths below are examples. Quote paths containing spaces. All commands accept --workspace ROOT, --project DIR, --global, --json, --verbose, --offline and repeated --set KEY=VALUE. Errors exit 1. Run returns the child exit code. When using run, put all manager options before --.

以下命令使用示例路径。默认工作区为最近包含 .dev/config.toml 的祖先目录，其次为全局默认 .dev（通过 global use/init 或 DEVENV_GLOBAL_DEV 配置），再其次为当前已选工作区或当前目录。显式 --workspace 或 --global 优先。指定 --output 或 --save-plan 时只创建新文件。写入类命令添加 --apply 才执行。保存的计划包含本机信息，请在原工作区复核后执行。

```powershell
devenv init --workspace D:\Projects --apply
devenv global
devenv global use D:\Projects\.dev --apply
devenv global init D:\DevGlobal\.dev --apply
devenv global clear --apply
devenv workspace add --workspace D:\Projects --apply
devenv workspace use --workspace D:\Projects --apply
devenv workspace
devenv scan --output inventory.json
devenv list
devenv config
devenv config set versions.java=21 --apply
devenv doctor --project .\app
devenv search java 21
devenv licenses android 24.0 --component 'platforms;android-35' --component platform-tools --json
devenv install android 24.0 --component 'platforms;android-35' --component platform-tools --save-plan android.json
devenv apply android.json --review-licenses
devenv install java 21 --save-plan jdk.json
devenv apply jdk.json
devenv update java 21
devenv register qt 6.8 D:\Qt\6.8\msvc2022_64
devenv register msvc 14.4 D:\ToolBin --exe cl.exe
devenv unregister qt 6.8
devenv setup --project .\app
devenv env --project .\app --shell powershell
devenv run --project .\app -- java -version
devenv migrate --project .\app
devenv storage --deep --min-mib 10 --output sizes.json
devenv report --from-scan sizes.json --format html --output sizes.html
devenv report --format md --output sizes.md
devenv storage --deep --record --apply
devenv clean
devenv clean build --project .\app
devenv remove node 22.14.0 --no-external-refs
devenv export --output manifest.json --apply
devenv restore manifest.json
devenv history
devenv rollback OPERATION_ID
```

Inspect saved plans before running apply. The fingerprint detects changes, it does not authenticate the author. Do not run plans supplied by third parties. JSON inventory output may include project notes. Shell modes are powershell, cmd and bash. Generated commands must be inspected before loading. Search Java by major, .NET by channel major, and Rust by current stable or explicit release. Use exact versions for removal, registration and migration. A preview of setup may access release indexes.

计划摘要用于发现改动，不能证明作者身份。不要执行他人提供的计划。环境脚本只供手动加载。Java 和 .NET 按主版本查询，Rust 查询稳定版或指定版本。注册、移除和迁移请给出确切版本。setup 预览可能查询官方版本索引。
