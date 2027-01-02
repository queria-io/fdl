# Contributing to fdl

## Prerequisites

- Python 3.11 or later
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

Set `FDL_RUST_BIN` to the `fdl` binary of release 0.51.0 to also check that the two commands continue each other's datasets.

## Project structure

See [the design overview](design/overview.md) for the architecture.

```
docs/                 — the documentation site (Blume); docs/spec/ is the specification, docs/ja/ the Japanese mirror
design/               — the design and the record of decisions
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

After each push to main, Prepare CLI release reads the first-parent history since the current version landed. Use a conventional PR title for merge commits or a conventional subject for squash and direct commits. The workflow creates or refreshes a single PR on `automation/cli-release` with the version, lockfile and changelog.

- `fix` and `perf` propose a patch. `feat` proposes a minor release.
- Breaking changes propose a minor release during 0.x and a major release after 1.0. The highest bump wins. Choose 1.0.0 manually.
- Other changes alone leave the version unchanged. Prereleases are manual.

Review the generated notes and approve workflow runs if GitHub prompts you. Changes on the automation branch may be overwritten. To retry generation, run Prepare CLI release on main. For a manual release, update the version with `uv version --no-sync <version>` and add a `## cli-v<version>` section to `CHANGELOG.md`.

The wheel build extracts this section for GitHub and tests the installed CLI against a local host. Obtain release approval before merging a version increase. After the tests and documentation checks pass on `main`, CI builds and tests the wheel, creates `cli-v<version>` at the tested commit, creates the GitHub release and starts the PyPI workflow. An unchanged version skips publication. An existing tag stops the release without moving the tag. If only the PyPI upload fails, rerun Publish with the existing tag. Merging to `main` can deploy the documentation.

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
