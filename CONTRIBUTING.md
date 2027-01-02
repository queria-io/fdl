# Contributing to fdl

## Prerequisites

- Python 3.11 or later
- A stable Rust toolchain and a linker for the initial source build or changes to Rust
- [uv](https://docs.astral.sh/uv/) for dependency management
- Node 22.19 or later, for the documentation

## Getting started

```bash
git clone https://github.com/queria-io/fdl.git
cd fdl
uv sync
uv run fdl --help
uv run pytest -n auto
```

The first `uv sync` builds the PyO3 module in editable mode. After changing Python files, use `uv run --no-sync fdl --help` or `uv run --no-sync pytest`. After changing Rust, run `cargo test -p fdl-core --locked` and `uv sync --locked` before running the Python tests. Building the core does not compile DuckDB.

Set `FDL_RUST_BIN` to the `fdl` binary of release 0.51.0 to also check that the two commands continue each other's datasets.

## Project structure

See [the design overview](design/overview.md) for the architecture.

```
docs/                 — the documentation site (Blume); docs/spec/ is the specification, docs/ja/ the Japanese mirror
design/               — the design and the record of decisions
core/                 — Rust version selection and descriptor validation
native/               — PyO3 bindings for fdl._core
src/fdl/
├── cli.py            — the fdl command
├── project.py        — a dataset folder and its state in .fdl/
├── descriptions/     — reading and checking *.fdl.yml and *.fdl.md
├── schemas/          — the JSON Schemas served at fdl.queria.io/schemas/v2/
├── add.py            — importing files as tables
├── ducklake.py       — reading a DuckLake catalog
├── commit.py         — freezing tables and descriptions into a commit
├── table.py          — writing Iceberg metadata; local.py reads it back
├── push.py, publish.py, restore.py, expire.py — the operations on a host
├── versions.py, releases.py — the version list and its records
├── store.py          — a folder or S3 as a host, and the writer lock
└── upstream.py       — dependencies and fdl-lock.json
tests/                — pytest
```

Change the specification first, then the code. Every page in `docs/` has a Japanese counterpart under `docs/ja/`; change both in the same pull request. Check the docs with `npm ci && npm run check`.

Report a vulnerability privately, as [SECURITY.md](SECURITY.md) says.

## Commits and releases

Use [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/). Mark breaking changes with `!` or a `BREAKING CHANGE:` footer. Review the public API stability policy in [decision #76](design/decisions.md) before releasing 1.0.0.

Update `version` in `pyproject.toml` and run `uv lock`. Keep the native package version in Cargo.toml and Cargo.lock in sync. Add a `## cli-v<version>` section to `CHANGELOG.md`. CI extracts the release notes and tests each installed CLI against a local host. Pull requests build one CPython 3.11+ abi3 wheel for each target (manylinux 2.17 and macOS on both x86-64 and arm64, plus Windows x64). For each Linux architecture, tests install the same wheel on Python 3.11 and 3.13. CI verifies the filenames and metadata, runs Twine checks and saves the five tested wheels with SHA256SUMS in the fdl-release artifact.

Obtain release approval before merging a version increase. On `main`, CI skips publication when the version is unchanged. For a version increase, CI waits for the tested wheel artifact and documentation checks, creates `cli-v<version>` at the tested commit, creates the GitHub release from the artifact and dispatches Publish on that tag. An existing tag stops the release without moving the tag. Publish checks the downloaded files against SHA256SUMS before sending all five to PyPI via Trusted Publishing. To retry a partial upload, select the same tag for both the workflow ref and the ref input. Existing files are skipped. Merging to `main` can deploy the documentation.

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

- Python 3.11+ — `X | Y` unions are fine; nothing newer
- All code comments, docstrings, and commit messages in English
