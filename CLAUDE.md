# CLAUDE.md

@AGENTS.md

Start with [the package design](design/package-core.md) ([日本語](design/package-core.ja.md)) and its acceptance checks.

## Development

```bash
uv sync
uv run fdl --help
uv run pytest -n auto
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

- Python 3.11+
- Write all code comments and docstrings in English
- Commit messages in English

## Commits and releases

Use [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/). Mark breaking changes with `!` or a `BREAKING CHANGE:` footer. Review the public API stability policy in [decision #76](design/decisions.md) before releasing 1.0.0.

Update `version` in `pyproject.toml` and run `uv lock`. After review and approval, a `cli-v<version>` tag builds the wheel, creates the GitHub release and publishes to PyPI. Merging to `main` can deploy the documentation.

## DuckLake gotchas

- Invoke DuckLake maintenance functions with a plain `CALL`. Wrapping the real
  invocation in a `SELECT` (e.g. `SELECT count(*) FROM ducklake_expire_snapshots(...)`)
  runs it in a read-only transaction: the filesystem deletes still happen but the
  catalog metadata changes are rolled back, leaving the catalog inconsistent.
  Use the `SELECT ... dry_run => true` form only for counting.
