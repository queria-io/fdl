---
title: CLI
---

Run project commands in the directory containing [datapackage.json](/reference/project). Relative command arguments start there.

## fdl --version

Print the installed CLI version and exit. This works outside a project.

## fdl self update

`fdl self update [VERSION]`

Update the CLI installed by the official installer. Omit the version to get the latest stable release. Specify a version to switch to that release, including an earlier one.

```sh
fdl self update 1.2.0
```

If checksum verification fails, the current executable stays in place. This command leaves datasets and lockfiles unchanged. Use `fdl update` to update a dataset dependency.

## fdl self uninstall

`fdl self uninstall`

Remove the CLI installed by the official installer. Projects, data and lockfiles remain on disk.

Both `fdl self` commands work outside a project. For Homebrew installations, use `brew upgrade fdl` or `brew uninstall fdl`. For a manual installation, replace or remove the executable yourself.

## fdl init

`fdl init NAME` creates a directory named after the dataset. It fails if a file or directory with that name already exists.

`fdl init` uses the current directory. If its name violates the [dataset naming rules](/reference/project), supply a name with `fdl init --name sales_data`. The `--name` option applies only when initializing the current directory.

An invalid dataset name or an existing `datapackage.json` stops initialization before any files change. The resulting project contains these three files.

- `datapackage.json` records the dataset name and an empty `resources` array.
- FDL creates `README.md` with the dataset name as its heading if missing. It leaves an existing README untouched.
- FDL creates `.gitignore` if missing and appends only the missing lines among `/.fdl/`, `/dist/` and `/site/`. It preserves existing lines.

With `"resources": []`, this is a working draft. Omit `$schema` until the first input resource is added. You can install dependencies and query them immediately, or [build from dbt](/guides/dbt). The generated [release](/spec/) must contain at least one table.

### Catalog project

`fdl init NAME --catalog` creates a directory for a [data catalog](/concepts/catalogs). Its `datapackage.json` starts with `"profile": "data-package-catalog"` and an empty `resources` array.

### Sample project

`fdl init --example` creates [coffee_shop/](/getting-started) with three CSV tables and the `main.sales` SQL model already registered. It uses bundled files and requires no network access. Run it without `NAME` or `--name`. An existing `coffee_shop` file or directory blocks creation. This empty draft cannot be built. Adding the first release sets `$schema` for Data Package 2.0.

## fdl add

`fdl add PATH --table SCHEMA.TABLE [--type COLUMN=TYPE]...`

Append the CSV to `resources` in `datapackage.json`. Repeat `--type` for each override. FDL writes explicit and inferred types to `schema.fields`. Duplicate table names fail. To change a source, edit its existing entry.

`fdl add URL`

In a catalog, supply the permanent HTTPS URL of a release’s `datapackage.json`. FDL assigns a unique local alias to each release and records it in `resources` with `profile` (`data-package`), `format` (`json`), `path` (URL) and `hash` (SHA-256 of the fetched file). Repeating an identical addition has no effect. A different URL or digest for the same dataset name and version fails.

## fdl build

In a catalog, `fdl build` verifies the references and digests in `resources` and uses each release descriptor’s `name` and `version` to generate a [DCAT 3 listing](/spec/catalog). It saves a local commit and writes `dist/catalog.jsonld`.

### Dataset builds

`fdl build [--no-profile] [--no-index]`

Run `run`, `test` and `commit` in order. On success, print the new commit ID and refresh `dist/` for local builds. Failure preserves the previous commit. Writing data to [remote storage](/reference/storage) during a build does not publish a release.

### dbt

`fdl build --dbt --select SELECTOR --table SCHEMA.TABLE [--full-refresh] [--no-profile] [--no-index]`

Run a [dbt build](/guides/dbt) with the given selector. Repeat `--table` for each output in the release. Require each output to resolve to a successfully built relation. Reject missing outputs, name collisions and failed tests before replacing any part of the dataset.

## fdl run

`fdl run [--dbt --select SELECTOR --table SCHEMA.TABLE [--full-refresh]]`

Check inputs and pinned dependencies, then import CSV files and run SQL models in the working DuckLake catalog. Reuse declared column types. For dbt, select outputs as in [build](#fdl-build). This step creates no commit.

## fdl test

Check working tables against their schemas and run applicable dbt tests. Report failed tables and causes. Testing neither commits nor distributes the result.

## fdl docs

- `fdl docs init [SCHEMA.TABLE]` generates missing [description files](/guides/metadata) from working tables or, if absent, the current commit. Reuse existing comments and dbt descriptions and preserve handwritten definitions.
- `fdl docs validate` checks table and column names and reports duplicate or conflicting definitions without aggregating data.

## fdl profile

Compute [statistics and sample rows](/reference/profiles) for the current data. Keep the results in the workspace until the next commit.

## fdl index

Generate configured search indexes from the working data after applying deletes. With no configured indexes, this command has no effect.

## fdl commit

`fdl commit [-m MESSAGE] [--no-profile] [--no-index]`

Validate and save the current data and descriptions, including Iceberg metadata and referenced files. On success, print the ID, select the new commit and refresh the local `dist/` output. Run `fdl run` first if inputs or models changed. Description edits alone require no model run.

Reuse valid test results and run missing checks. Include profiles and configured indexes by default, generating only what cannot be reused. `--no-profile` excludes statistics and samples, and `--no-index` excludes indexes, even if already generated. Required checks still run.

## fdl status

Report unsaved changes to data, descriptions, profiles and indexes.

## fdl diff

`fdl diff [ID]` compares the workspace with the given commit, defaulting to the current commit.

## fdl log

List commit IDs, messages and tags.

## fdl restore

`fdl restore ID` restores data, descriptions, profiles and indexes to the workspace. Unsaved changes block restoration. Source CSV, SQL, project files and history stay intact. Use `fdl commit` to save the restored state.

## fdl tag

`fdl tag VERSION [--commit ID]`

Assign a [version name](/reference/project) to the selected commit, defaulting to the current commit. A name cannot move to a different commit. Tagging leaves data and `dist/datapackage.json` unchanged.

## fdl preview

`fdl preview [--commit ID]`

Use `--commit` to inspect a saved [commit](/concepts/versioning). An unknown ID fails the command.

In a catalog project, browse the datasets listed in the selected commit. The following SQL features apply to dataset projects.

See the [dataset catalog](/reference/catalog) for available metadata and SQL restrictions.

Start a local web server and print a loopback URL. Run read-only SQL in the browser against the selected commit (by default, the current commit) (`schema.table`) and installed dependencies (`alias.schema.table`). Dependencies work without a local build. Stop the server with Ctrl+C. For native SQL sessions, [open the release in DuckDB](/integrations/duckdb).

## fdl export --site

In a catalog, `fdl export --site` writes `site/index.html` and `site/catalog.jsonld` from the current commit. It requires no tag and does not copy tables, upload files or register releases.

### Dataset export

`fdl export --site [--tag VERSION] [--base-url URL]`

`fdl export --site --from URL`

Local export selects a tag as in [publish](#fdl-publish) and writes it as the release `version`.

Write the `fdl preview` viewer to `site/` as a [static site](/guides/site). This command does not build tables, start a server or upload files.

- `--base-url` sets the final HTTPS site directory, ending in `/`. Bundle the local release, resolve Iceberg references under `dataset/` for that destination and recompute affected hashes. Fail on unresolved local paths. Re-export for a different location.
- By default, bundle the selected commit under `site/dataset/`. The viewer maps references in the pinned snapshot to relative paths within the site. Leave `dist/` unchanged. Fail if any required file cannot be bundled.
- With `--from`, pin the HTTPS URL and SHA-256 of a published descriptor without copying data files. Reject embedded credentials and signed URLs.

Replace previous output only after generation and validation succeed. Refuse to write into a nonempty directory unless it is a recognized FDL site output.

## Registry selection

For named datasets, [configure the registry](/reference/configuration) or use `--registry URL` for one command. Paths and direct URLs bypass registry lookup.

### fdl config

```text
fdl config set KEY URL
fdl config get KEY
fdl config unset KEY
```

Use `registry` or `@HANDLE:registry` as the key. The commands save a user setting, display the effective origin or remove the setting, respectively.

## fdl push

`fdl push [REMOTE]`

Sync the current commit and reachable history to a development [repository](/spec/storage). Manage source CSV and SQL files separately. Use a team-only destination because history can include unapproved data. Exclude uncommitted changes and local tags. Distribution files and registry entries stay unchanged.

`REMOTE` is a repository path or URL. The first successful `push` or `pull` records it if no default exists. Fail if neither a destination nor a default is available, or if histories diverge.

## fdl pull

`fdl pull [REMOTE]`

Fetch development history and fast-forward the local commit. Stop on unsaved changes or divergent histories. Use [fdl update](#fdl-update) for installed dependencies.

## fdl publish

`fdl publish PREFIX [--tag VERSION] [--no-latest]`

[Distribute a release](/guides/share) from a tagged commit. Include the dataset name in `PREFIX`. Omit `--tag` only when the current commit has exactly one tag.

Write the version in `PREFIX/versions/VERSION/datapackage.json` and update `PREFIX/latest` last. Use `--no-latest` to backfill an older version. Reject conflicting content at an existing version. Leave permissions and registry entries unchanged.

## fdl registry publish

`fdl registry publish @HANDLE/NAME --from HTTPS_DESCRIPTOR [--registry URL]`

Register a hosted release in a [registry](/guides/registry). Require publisher authorization and a matching dataset name and a valid `version` in the remote descriptor. Register the verified URL and digest together. Repeating the same registration succeeds. Reject a different URL or digest for an existing version.

`fdl registry publish @HANDLE --from CATALOG_URL [--registry URL]`

With only the publisher handle, register the HTTPS URL of a hosted `catalog.jsonld` and authorize periodic synchronization, including future additions. This requires a registry that supports catalog sync. Both forms default to [Queria](/integrations/queria) unless you [select another registry](/reference/configuration).

## fdl clone

`fdl clone --repository REMOTE DIRECTORY`

Fetch development history into a new directory and set `REMOTE` as the default for `push` and `pull`.

`fdl clone DESCRIPTOR DIRECTORY [--registry URL]`

Create a new project in a new directory named with a valid dataset name. Install the selected release under its dataset name and pin it in the lockfile. Reject an existing destination. This operation does not copy the publisher’s build project or guarantee offline access to remote data.

## fdl install

`fdl install DESCRIPTOR --as ALIAS [--registry URL]`

Bind a local descriptor or HTTPS URL to an unused SQL alias. Verify the dependency graph and retain verified local files by digest under `.fdl/`. Record the selection in [datapackage.lock](/spec/lock).

For `install`, `clone` and `update`, `DESCRIPTOR` also accepts `@HANDLE/NAME@VERSION`. Resolve the exact version via the configured registry and verify the descriptor against the registered digest before changing the lock.

## fdl update

`fdl update ALIAS --from DESCRIPTOR [--registry URL]`

Replace an installed selection explicitly. A missing alias fails. Other roots keep their versions. See [dependency management](/guides/dependencies).

## Exit status

Success returns zero. Failure returns a nonzero status and reports the cause on standard error. Distinguish bad configuration, missing input, unsupported features, denied access, integrity failure and release conflicts. A failed query never counts as an empty result.

## Rust core and CLI

The official `fdl` command and the FDL core are written in Rust. The CLI handles arguments, output and exit status. The core validates dataset metadata, resolves dependencies and verifies release contents. These operations can run without launching a CLI process.

The [dataset release format](/spec/) and [dependency lock](/spec/lock) define interoperability. A Python or JavaScript reader can read the files directly. For example, resolving `geo.main.places` must select the same pinned release as the CLI, even after a newer release appears.
