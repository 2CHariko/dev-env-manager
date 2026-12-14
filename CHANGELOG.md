# Changes

## 1.2.1

- Keep independent `.dev` workspaces isolated from `global_dev/config.toml` so tool versions pinned in the global store do not trigger false missing-tool errors in independent or uninitialized workspaces; share cross-store defaults via `~/.dev-env-manager/config.toml`.
- Normalize Windows 8.3 short paths in `same_path` and `global init`.
- Report `scope`, `dev`, `initialized`, and an actionable `hint` in `config`/`doctor` when `--workspace` targets an uninitialized `.dev` while an ancestor or global `.dev` is available, and update `SKILL.md` guidance accordingly.

## 1.2.0

- Support a global default `.dev` directory alongside independent per-workspace `.dev` directories via `global`, `global use`, `global init`, `global clear`, `--global`, and `DEVENV_GLOBAL_DEV`.
- Automatically fall back to the configured global `.dev` for projects outside any initialized workspace while keeping `init` independent, `trusted` scoped per project/workspace, and writer locks keyed by `.dev` directory.
- Write minimal `.dev/config.toml` files on `init` so independent workspaces inherit user and global `.dev` defaults (excluding `[paths]` to avoid registry collisions).

## 1.1.0

- Install globally with Vercel Skills CLI or use the offline installer with a selectable skill directory.
- Discover inherited Claude, Gemini and Copilot project guidance alongside AGENTS.md. Invalidate plans when rules change.
- Serialize workspace mutations within a Windows session. Test global installation in a disposable profile in CI.
- Migration from 1.0.x is manual. See the README before removing the old Codex copy.

## 1.0.1

- Check Android component licenses and dependencies before installation. Group missing terms by license and report machine-readable status.
- Resume saved plans after human review. Interactive review uses the selected SDK's official license prompts and never sends answers.
- Add Windows tests for missing, declined, accepted and unknown requirements, plus a fresh SDK smoke check.

## 1.0.0

First Windows release with a standalone CLI and Codex Skill, workspace policies, SDK providers, NTFS audits, migration previews and recovery.
