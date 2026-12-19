---
title: CLI
---

Relative paths start in the working directory. Brackets mark optional arguments.

| Task | Commands | Working directory |
| --- | --- | --- |
| Use data | [install](#fdl-install), [duckdb](#fdl-duckdb), [update](#fdl-update) | Your analysis or app directory. No initialization required. |
| Create a dataset | [add](#fdl-add), [build](#fdl-build), [preview](#fdl-preview) | The directory containing the project [datapackage.json](/reference/project) |
| Distribute a release | [tag](#fdl-tag), [publish](#fdl-publish) | The dataset project |
| Export a catalog | [export --registry](#fdl-export-registry) | The registry repository |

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

### Dataset

`fdl init NAME` creates a directory named after the dataset. It fails if a file or directory with that name already exists.

`fdl init` uses the current directory. If its name violates the [dataset naming rules](/reference/project), supply a name with `fdl init --name sales_data`. The `--name` option applies only when initializing the current directory.

An invalid dataset name or an existing `datapackage.json` stops initialization before any files change. The resulting project contains these three files.

- `datapackage.json` records the dataset name and an empty `resources` array.
- FDL creates `README.md` with the dataset name as its heading if missing. It leaves an existing README untouched.
- FDL creates `.gitignore` if missing and appends only the missing lines among `/.fdl/`, `/dist/` and `/site/`. It preserves existing lines.

With `"resources": []`, this is a working draft. Omit `$schema` until the first input resource is added. You can install dependencies and query them immediately. The generated [release](/spec/) must contain at least one table.

### Sample project

`fdl init --example` creates [coffee_shop/](/guides/create) with four CSV tables, including the precomputed `data/sales.csv`, already registered. It uses bundled files and requires no network access. Run it without `NAME` or `--name`. An existing `coffee_shop` file or directory blocks creation.

### Registry

`fdl init NAME --registry URL`

Create a private registry repository in `NAME` with an empty initial commit on `main`. Use the final HTTPS origin as `URL`. Allocate one publisher ID per handle before the first proposal. Reuse it across concurrent proposals and later updates.

## fdl add

`fdl add PATH --table SCHEMA.TABLE [--type COLUMN=TYPE]...`

Append the CSV or Parquet file to `resources` in `datapackage.json`. Repeat `--type` for each override. FDL writes explicit and inferred types to `schema.fields`. Duplicate table names fail. To change a source, edit its existing entry.

## fdl build

`fdl build [--no-profile] [--no-index]`

Check the project definition and locked dependencies. Run the optional `build` entry in `fdl:scripts` once. Import the CSV or Parquet files in `resources`, validate columns, types and descriptions, then commit. On success, print the ID and refresh `dist/` without a release version. This command does not publish.

By default the commit includes [statistics and sample rows](/reference/profiles) and configured search indexes. Use `--no-profile` to exclude statistics and sample rows or `--no-index` to exclude indexes, even if already generated.

Failure preserves the previous commit and `dist/`. FDL cannot undo changes made by scripts.

## fdl run

`fdl run NAME`

Run only the named [`fdl:scripts`](/reference/project#fdlscripts) command from the project root. Missing names, undefined entries and command failures are errors. Scripts never run on `clone`, `install`, `update`, `preview` or `publish`. FDL performs no import or commit.

Use `fdl run build` to generate files alone. For the complete workflow, run `fdl build` once. See [Running external tools](/guides/scripts).

## fdl test

Check declared files against their schemas and report failures by table without committing. To run a project-defined `test` script, use `fdl run test`.

## fdl docs

- `fdl docs init [SCHEMA.TABLE]` generates missing [description files](/guides/metadata) from working tables or, if absent, the current commit. Reuse existing comments and preserve handwritten definitions.
- `fdl docs validate` checks table and column names and reports duplicate or conflicting definitions without aggregating data.

## fdl profile

Compute [statistics and sample rows](/reference/profiles) for the current data. Keep the results in the workspace until the next commit.

## fdl index

Generate configured search indexes from the working data after applying deletes. With no configured indexes, this command has no effect.

## fdl commit

`fdl commit [-m MESSAGE] [--no-profile] [--no-index]`

Import changed inputs and validate data and descriptions without running scripts. After `fdl restore`, use the restored snapshot. Save the Iceberg metadata and referenced files, print the new commit ID and refresh `dist/` on success.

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

## fdl duckdb

`fdl duckdb [--ui]`

Open an interactive DuckDB shell with the datasets recorded in the current directory’s `datapackage.lock` attached read-only. Use `coffee_shop.main.sales` in SQL, or `cafe.main.sales` if you installed the dataset with `--as cafe`.

Use `--ui` to open [DuckDB UI](https://duckdb.org/docs/stable/core_extensions/ui) with the same attachments. SQL runs in the local DuckDB process. Loading the UI extension and frontend may require network access. Press Ctrl+C in the terminal to stop the UI.

## fdl preview

`fdl preview [--commit ID]`

Use `--commit` to inspect a saved [commit](/concepts/versioning). An unknown ID fails the command.

See the [dataset catalog](/reference/catalog) for available metadata and SQL restrictions.

Start a local web server and print a loopback URL. Run read-only SQL in the browser. Press Ctrl+C to stop the server.

- Use `main.sales` for a table in the current or selected commit.
- Use `coffee_shop.main.sales` for an installed table. A `datapackage.lock` is enough to open installed datasets without a build.

To query installed tables in local DuckDB, use [fdl duckdb](#fdl-duckdb).

## fdl export --site

`fdl export --site [--tag VERSION] [--base-url URL]`

`fdl export --site --from URL`

Local export selects a tag as in [publish](#fdl-publish) and writes it as the release `version`.

Write the `fdl preview` viewer to `site/` as a [static site](/guides/site). This command does not build tables, start a server or upload files. Installed dependencies visible in the preview are not bundled.

- `--base-url` sets the final HTTPS site directory, ending in `/`. Bundle the local release, resolve Iceberg references under `dataset/` for that destination and recompute affected hashes. Fail on unresolved local paths. Re-export for a different location.
- By default, bundle the selected commit under `site/dataset/`. The viewer maps references in the pinned snapshot to relative paths within the site. Leave `dist/` unchanged. Fail if any required file cannot be bundled.
- With `--from`, pin the HTTPS URL and SHA-256 of a published descriptor without copying data files. Reject embedded credentials and signed URLs. This option excludes `--tag` and `--base-url`.

Replace previous output only after generation and validation succeed. Refuse to write into a nonempty directory unless it is a recognized FDL site output.

## Registry selection

For named datasets, [configure the registry](/reference/configuration) or use `--registry URL` for one command. Direct descriptor paths and URLs and local publication with `--repository DIR` bypass these settings.

### fdl config

```text
fdl config set KEY URL
fdl config get KEY
fdl config unset KEY
```

Use `registry` or `HANDLE:registry` as the key. The commands save a user setting, display the effective origin or remove the setting, respectively.

## fdl branch

`fdl branch NAME`

Create a branch at the current commit and switch to it. Branch commands work in dataset and registry repositories. Start each name with a letter or digit and use only letters, digits, `_` and `-`.

## fdl switch

`fdl switch NAME`

Switch to an existing branch.

## fdl merge

`fdl merge NAME`

Merge the named branch into the current branch.

- Datasets allow only fast-forward merges.
- Registries compare changes against the common ancestor. Merge changes to different datasets automatically. If both branches changed the same dataset, accept identical results and stop on conflicting changes. Recompute listing digests after merging.

Operators enforce branch protection and review. FDL does not grant approvals.

## fdl push

`fdl push [REMOTE]`

Push the current branch’s history to a private [repository](/spec/storage). Updates to the remote branch of the same name must fast-forward. Exclude uncommitted changes and local tags. Manage source CSV and SQL files separately. Deployment is a separate operation.

`REMOTE` is a repository path or URL. The first successful `push` or `pull` records it if no default exists. Fail if neither a destination nor a default is available, or if histories diverge.

## fdl pull

`fdl pull [REMOTE]`

Fast-forward the current branch from the same branch on the remote. Stop on unsaved changes or divergent histories. Use [fdl update](#fdl-update) for installed dependencies.

`fdl pull [REMOTE] --branch NAME`

To review a proposal on another machine, create or fast-forward the matching local branch and switch to it. Leave other branches unchanged.

## Dataset names and paths

For `install`, `clone` and `update --from`, use the [registry identifier](/spec/registry) `handle/dataset` or `handle/dataset@version`. For `publish`, use `handle/dataset` as the destination and select the version with `--tag`.

Start local relative paths with `./` or `../`. Absolute paths also work. Even if a matching directory exists, `example/coffee_shop` targets the registry and `./example/coffee_shop` targets local storage.

## fdl publish

Run in the dataset project. Distribute the tagged commit without rebuilding or sending development history.

`--repository` requires `--tag`. For other destinations, omit `--tag` only when the current commit has exactly one tag.

### Publish to a registry

`fdl publish HANDLE/NAME [--tag VERSION] [--registry URL]`

The default destination is [queria.io](/integrations/queria). You can [select another registry](/reference/configuration). Publishing requires authorization for `HANDLE`. The dataset name must match `NAME`.

The service validates the release and commits its catalog entry and immutable release reference to the registry repository. Existing versions cannot be overwritten.Identical retries succeed.

- If direct publication is allowed, update `main` only if its tip has not changed since validation.
- If review is required, commit to a private proposal branch and return `pending` with the commit ID. The release appears in the [catalog](/guides/registry) only after integration into `main` and deployment.

### Add to a local registry

`fdl publish HANDLE/NAME --tag VERSION --repository DIR`

`DIR` is a registry working copy. Commit the catalog entry and immutable release reference on its current branch without pushing or deploying. This form excludes `--registry`.

### Distribute directly to storage

`fdl publish PREFIX [--tag VERSION] [--no-latest]`

Include the dataset name in the [distribution prefix](/guides/share). This does not list the release in a registry.

Write the version in `PREFIX/versions/VERSION/datapackage.json` and update `PREFIX/latest` last. Use `--no-latest` to backfill an older version. Reject conflicting content at an existing version. Leave permissions and registry entries unchanged.

## fdl export --registry

`fdl export --registry --output DIR`

The operator or a trusted deployment job runs this from the latest registry `main`. If review is required, the operator checks approval before export. Write public releases and [listings](/reference/registry-api) to a dedicated empty directory. Exclude private history and proposals.

Deploy separately. On additions, withdrawals and default changes, update digests from the version list through the root. Keep staged files private until the [deployment switch](/spec/registry).

## fdl clone

`fdl clone --repository REMOTE DIRECTORY`

Clone a dataset or registry repository into a new directory, check out `main` and set `REMOTE` as the default for `push` and `pull`.

`fdl clone DESCRIPTOR DIRECTORY [--registry URL]`

Create a new project in a new directory named with a valid dataset name. Install the selected release under its dataset name and pin it in the lockfile. Reject an existing destination. This operation does not copy the publisher’s build project or guarantee offline access to remote data.

## fdl install

`fdl install DESCRIPTOR [--as ALIAS] [--registry URL]`

Run in the directory where you want to use the data. It can already contain files. You can skip `fdl init`. Installation does not create `datapackage.json`.

Use one of these forms for `DESCRIPTOR` in `install`, `clone` and `update --from`.

| Source | Example | Regular `fdl update` |
| --- | --- | --- |
| Registry default | `example/coffee_shop` | Update |
| Exact version | `example/coffee_shop@1.0.0` | Pinned |
| HTTPS descriptor | `https://data.example.org/coffee_shop/1.0.0/datapackage.json` | Pinned |
| Local descriptor | `../releases/coffee_shop/versions/1.0.0/datapackage.json` | Pinned |

For registry installs, select a release from the version list and verify the descriptor against the registered digest. Specify `@VERSION` if there is no unique default (`fdl:default`).

SQL uses the dataset name unless you supply an alias with `--as`. A name collision fails without changing the lockfile. Choose an unused alias to [install datasets with the same name or multiple versions of one dataset](/guides/install#when-dataset-names-collide).

Verify dependencies before recording versions and references in [datapackage.lock](/spec/lock). Keep verified local files by digest under `.fdl/`. Reading remote data may still require network access.

## fdl update

```text
fdl update
fdl update ALIAS
fdl update ALIAS --from DESCRIPTOR [--registry URL]
```

With no arguments, update all direct dependencies installed from a registry without a version. Pass an alias to update only that dependency. Both forms use the publisher’s default version at the original registry.

Both forms skip dependencies pinned by `@VERSION`, HTTPS URL or local path, even when named explicitly. An unknown alias is an error.

Use `--from` to change a pin. Pass `HANDLE/NAME@VERSION` to pin a specific version or `HANDLE/NAME` to switch to the default immediately and follow it on future updates.

```sh
fdl update coffee_shop --from example/coffee_shop@1.0.1
```

If verification fails, the entire lockfile stays unchanged. See [dependency updates](/guides/dependencies).

## Exit status

Success returns zero. Failure returns a nonzero status and reports the cause on standard error. Distinguish bad configuration, missing input, unsupported features, denied access, integrity failure and release conflicts. A failed query never counts as an empty result.

## Rust core and CLI

The official `fdl` command and the FDL core are written in Rust. The CLI handles arguments, output and exit status. The core validates dataset metadata, resolves dependencies and verifies release contents. These operations can run without launching a CLI process.

The [dataset release format](/spec/) and [dependency lock](/spec/lock) define interoperability. A Python or JavaScript reader can read the files directly. For example, resolving `geo.main.places` must select the same pinned release as the CLI, even after a newer release appears.
