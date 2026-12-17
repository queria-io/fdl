# Contributing to fdl

## Engineering design

See the [design index](design/README.md), [build acceptance cases](design/build.md) and [DuckDB attachment cases](design/duckdb.md). When changing behavior, update the public contract, the related internal decisions and the acceptance cases together. Link executable tests when available and mark cases that still need automation.

## dbt compatibility

Every official build backend must support the [dbt workflow](docs/guides/dbt.md) locally without a catalog server. With dependencies and the FDL extension for DuckDB installed, use local inputs and verify that the build, dbt tests and direct DuckDB queries succeed with network access and socket listening disabled. A temporary loopback catalog also fails this requirement. Before changing the storage backend, run the same project against both backends and check that it can:

- Build a source, a staging view and two dependent outputs using macros and `ref`. Check column types, descriptions and row multiplicity through the published Iceberg tables.
- Update a selected incremental model twice with the same keyed input. Check that the result matches a full refresh and that an unrelated output remains unchanged.
- Fail a data test after one output succeeds. Verify that readers still see the previous complete release. Fix the input, retry and check both the new release and the retained one.

## Replacing DuckLake in the builder

Keep DuckLake as the baseline. An Iceberg-only builder must pass the local SQL and dbt checks above and the following comparisons using identical inputs and changes.

- Measure a large append, a known partition replacement and repeated corrections and deletes across partitions. Include change detection, publication and subsequent reads. Report elapsed time, peak memory, temporary disk, bytes transferred and request counts.
- Interrupt publication before and after the release becomes visible. Retry the same batch and race two writers against the same parent. Verify that readers see complete releases, no rows are duplicated and no accepted update is silently lost.
- Compact after repeated updates, then run cleanup. Compare schemas and rows including duplicates for the current release and each retained release. Restore an older release and repeat the checks.

Document which operations use supported library APIs, which require FDL code and which need manual recovery. Compare that ongoing work with maintaining the DuckLake-to-Iceberg conversion. Switch only if the replacement reduces overall maintenance without requiring FDL to implement a database engine.

## Prerequisites

- Python 3.10 or later
- [uv](https://docs.astral.sh/uv/) for dependency management
- Node 22.19 or later, for the documentation

## Getting started

```bash
git clone https://github.com/queria-io/fdl.git
cd fdl
uv sync
uv run fdl --help
uv run pytest
```

## Project structure

```
docs/                 — the documentation site (Blume); docs/spec/ is the specification, docs/ja/ the Japanese mirror
design/               — implementation decisions, open questions and acceptance cases outside the docs site
cases/                — collection and expiry fixtures for the existing Python implementation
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

## Commit conventions

Follow [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/). [python-semantic-release](https://python-semantic-release.readthedocs.io/) reads the commit messages to choose the next version and write CHANGELOG.md:

- `fix:` releases a patch (0.5.0 → 0.5.1)
- `feat:` releases a minor version (0.5.0 → 0.6.0)
- A breaking change, marked with `!` (`feat!:`, `refactor!:`) or a `BREAKING CHANGE:` footer, also releases a minor version while the version is below 1.0 (`major_on_zero = false`)
- `docs:`, `refactor:`, `test:`, `chore:`, `ci:` and the rest release nothing

Mark every breaking change: a removed command or option, a changed API, or a changed file or settings format.

## Releases

There is no manual step. The Release workflow runs on every push to `main`. When the commits since the last release hold a `feat:` or `fix:` (breaking or not), python-semantic-release:

1. Chooses the next version from the commit types
2. Updates the version in pyproject.toml
3. Writes the entries in CHANGELOG.md
4. Commits that, and creates the tag and the GitHub release
5. Starts the Publish workflow, which builds the tag and publishes it to PyPI, and the Docs workflow

So merging a `feat:` or `fix:` publishes it. Merge a breaking change only when its readers are ready for it. If the upload to PyPI fails, run the Publish workflow again with the tag.

Do not edit the version in pyproject.toml or CHANGELOG.md by hand.

## Documentation

The documentation is built with [Blume](https://www.npmjs.com/package/blume) (Node 22.19 or later) and deployed to [fdl.queria.io](https://fdl.queria.io/) by GitHub Pages.

To preview it locally:

```bash
npm ci
npm run dev
```

`npm run check` builds and validates it strictly, as CI does on every pull request.

The site deploys on a push to `main` that changes `docs/`, `public/`, `blume.config.ts` or the npm files, and after every release.

## Code style

- Python 3.10+ — `X | Y` unions are fine; nothing newer
- All code comments, docstrings, and commit messages in English
