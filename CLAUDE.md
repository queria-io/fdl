# CLAUDE.md

@AGENTS.md

For FDL v2, start with [the package design](design/package-core.md) ([日本語](design/package-core.ja.md)) and its acceptance checks.

## Development

```bash
uv sync
uv run fdl --help
uv run pytest
```

Docs (Blume, served at https://fdl.queria.io):

```bash
npm ci
npm run dev
npm run check   # blume build --strict && blume validate --strict
```

The pages under `docs/spec/` are the specification. Change the spec first, then the code.

English is the source; `docs/ja/` mirrors every page in Japanese. Change both in the same PR (plain です・ます, 「バージョン」 not 「版」).

## Code style

- Python 3.10+ — `X | Y` unions are fine; nothing newer (no `typing.Self`, `except*`, `datetime.UTC`)
- Write all code comments and docstrings in English
- Commit messages in English

## Commit conventions

Follow [Conventional Commits](https://www.conventionalcommits.org/ja/v1.0.0/).
python-semantic-release がコミットメッセージからバージョンを自動決定する。

リリースに影響するタイプ:
- `fix:` → パッチバージョン (0.5.0 → 0.5.1)
- `feat:` → マイナーバージョン (0.5.0 → 0.6.0)
- `!` 付き (例: `refactor!:`, `feat!:`) → マイナーバージョン (major_on_zero=false のため)
- `refactor:`, `docs:`, `chore:`, `test:`, `ci:` など → リリースなし

破壊的変更 (コマンド削除、API変更、設定形式変更) は必ず `!` を付けるか、フッターに `BREAKING CHANGE:` を記載する。

## Releases

Releases are handled by python-semantic-release via GitHub Actions: the Release workflow runs on every push to main and releases when there is a `feat:` or `fix:`. A breaking change is released as soon as it is merged, so merge it only when its readers are ready. Do not manually edit the version in pyproject.toml or modify CHANGELOG.md.

## DuckLake gotchas

- Invoke DuckLake maintenance functions with a plain `CALL`. Wrapping the real
  invocation in a `SELECT` (e.g. `SELECT count(*) FROM ducklake_expire_snapshots(...)`)
  runs it in a read-only transaction: the filesystem deletes still happen but the
  catalog metadata changes are rolled back, leaving the catalog inconsistent.
  Use the `SELECT ... dry_run => true` form only for counting.
