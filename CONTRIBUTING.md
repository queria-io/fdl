# Contributing to fdl

## Prerequisites

- Rust via rustup using `rust-toolchain.toml`
- Python 3.10 or later for the legacy suite
- [uv](https://docs.astral.sh/uv/) for dependency management
- Node 22.19 or later, for the documentation

## Getting started

```bash
git clone https://github.com/queria-io/fdl.git
cd fdl
cargo run --locked -p fdl -- --help
cargo fmt --all -- --check
cargo clippy --all-targets --locked -- -D warnings
cargo test --locked
```

The root Python project contains the legacy CLI. To test it separately, run

```bash
uv sync
uv run pytest
```

## Project structure

The current CLI, its tests and schemas live in `crates/fdl/`. See [the design overview](design/overview.md) for the architecture. The root also contains the documentation and legacy Python implementation.

```
docs/                 — the documentation site (Blume); docs/spec/ is the specification, docs/ja/ the Japanese mirror
cases/                — gc.json and expire.json, the cases every implementation of collection and expiry must pass
src/fdl/
├── layout.py         — where each file of a dataset sits
├── version.py        — version.json and version IDs
├── refs.py           — reading refs and moving them on condition
├── catalog.py        — DuckLake catalogs in SQLite and DuckDB, and the conversion
├── declared.py       — declarations: primary keys, assets, profiles and dependencies in tables.json
├── diff.py           — what changed between versions or in a working metadata
├── merge.py          — the three-way merge of tables, rows and cells
├── mirror.py         — copying the version a dataset's default branch holds to another store
├── objects.py        — assets
├── profiles.py       — the profile of each table
├── repo.py           — the operations: init, clone, commit, push, log, branches and tags, expire, gc, withdraw
├── config.py         — the user's settings (author, credential helpers)
├── store.py          — what a store has to provide
├── stores.py         — a folder, S3 and a host over HTTP as stores
└── cli.py            — the fdl command
tests/                — pytest; tests/http_repo.py is a small host over HTTP for the tests
```

Change the specification first, then the code. Every page in `docs/` has a Japanese counterpart under `docs/ja/`; change both in the same pull request. Check the docs with `npm ci && npm run check`.

Report a vulnerability privately, as [SECURITY.md](SECURITY.md) says.

## Commits and releases

Use [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/). Mark breaking changes with `!` or a `BREAKING CHANGE:` footer. Review the public API stability policy in [decision #76](design/decisions.md) before releasing 1.0.0.

Update `crates/fdl/Cargo.toml` and `Cargo.lock` together. After review and approval, a `cli-v<version>` tag starts the Rust CLI build, GitHub release and PyPI publication. Merging to `main` can deploy the documentation. The legacy Python release workflow is manual and is not used for Rust releases.

## Documentation

The documentation is built with [Blume](https://www.npmjs.com/package/blume) (Node 22.19 or later) and deployed to [fdl.queria.io](https://fdl.queria.io/) by GitHub Pages.

To preview it locally:

```bash
npm ci
npm run dev
```

`npm run check` builds and validates it strictly, as CI does on every pull request.

The site deploys on a push to `main` that changes `docs/`, `public/`, `blume.config.ts`, the CLI schemas or the npm files.

## Code style

- Python 3.10+ — `X | Y` unions are fine; nothing newer
- All code comments, docstrings, and commit messages in English
