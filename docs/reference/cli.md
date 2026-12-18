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

- `datapackage.json` records the dataset name, version `1.0.0` and an empty `resources` array.
- FDL creates `README.md` with the dataset name as its heading if missing. It leaves an existing README untouched.
- FDL creates `.gitignore` if missing and appends only the missing lines among `/.fdl/`, `/dist/` and `/site/`. It preserves existing lines.

With `"resources": []`, this is a working draft. Omit `$schema` until the first input resource is added. You can install dependencies and query them immediately, or [build from dbt](/guides/dbt). The generated [release](/spec/) must contain at least one table.

### Sample project

`fdl init --example` creates [coffee_shop/](/getting-started) at version `1.0.0` with three CSV tables and the `main.sales` SQL model already registered. It uses bundled files and requires no network access. Run it without `NAME` or `--name`. An existing `coffee_shop` file or directory blocks creation.

## fdl add

`fdl add PATH --table SCHEMA.TABLE [--type COLUMN=TYPE]...`

Append the CSV to `resources` in `datapackage.json`. Repeat `--type` for each override. FDL writes explicit and inferred types to `schema.fields`. Duplicate table names fail. To change a source, edit its existing entry.

## fdl build

On success, save a commit and print its ID. The build does not publish it.

Run the build in DuckLake through DuckDB. Freeze the completed snapshot and prepare an Iceberg release. Resolve destination-specific paths during publication.

Merge [optional table descriptions](/guides/metadata) into the release descriptor. Conflicting definitions stop the build.

Validate sources and locked dependencies. Verify every table before replacing the previous build. Local builds use `dist/`. A [remote build](/reference/storage) can stage data in the destination store. A failed build preserves the previous output. A rebuild uses the recorded types.

### dbt

`fdl build --dbt --select SELECTOR --table SCHEMA.TABLE [--full-refresh]`

Run a [dbt build](/guides/dbt) with the given selector. Repeat `--table` for each output in the release. Require each output to resolve to a successfully built relation. Reject missing outputs, name collisions and failed tests before replacing any part of the dataset.

## fdl preview

`fdl preview [--commit ID]`

Use `--commit` to inspect a saved [commit](/concepts/versioning). An unknown ID fails the command.

See the [dataset catalog](/reference/catalog) for available metadata and SQL restrictions.

Start a local web server and print a loopback URL. Run read-only SQL in the browser against the selected commit (by default, the last successful build) (`schema.table`) and installed dependencies (`alias.schema.table`). Dependencies work without a local build. Stop the server with Ctrl+C. For native SQL sessions, [open the release in DuckDB](/integrations/duckdb).

## fdl export --site

`fdl export --site [--base-url URL | --from URL]`

Write the `fdl preview` viewer to `site/` as a [static site](/guides/site). This command does not build tables, start a server or upload files.

- `--base-url` sets the final HTTPS site directory, ending in `/`. Bundle the local release, resolve Iceberg references under `dataset/` for that destination and recompute affected hashes. Fail on unresolved local paths. Re-export for a different location.
- By default, bundle the last successful local build under `site/dataset/`. The viewer maps references in the pinned snapshot to relative paths within the site. Leave `dist/` unchanged. Fail if any required file cannot be bundled.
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

`fdl push PREFIX [--commit ID]`

For reviewed releases, supply the reviewed commit ID. The default is the last successful build at command start. An unavailable commit stops the command before transfer.

Publish the verified build at `PREFIX/VERSION/`. Skip uploads of verified identical objects at the destination. Include the dataset directory in the prefix. Identical retries succeed. Conflicting bytes require a new version. Access settings and registry entries stay unchanged. See [distribution](/guides/share).

`fdl push @HANDLE/NAME --from HTTPS_DESCRIPTOR [--registry URL]`

Register a hosted release in a [registry](/guides/registry). Require publisher authorization and a matching dataset name and version in the project and remote descriptor. Register the verified URL and digest together. Repeating the same registration succeeds. Reject a different URL or digest for an existing version.

## fdl clone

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
