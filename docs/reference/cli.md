---
title: CLI
---

Run `fdl init` from the parent directory. Run all other commands in the directory containing [datapackage.json](/reference/project). Relative command arguments start there.

## fdl init

`fdl init NAME`

Create `NAME/datapackage.json` at version `1.0.0`. An existing directory or file at that path blocks creation. Choose another name to keep the existing project.

The initial `"resources": []` is a working state for an empty project. You can install and query dependencies immediately. Add at least one resource before building a [Data Package](/spec/).

## fdl add

`fdl add PATH --table SCHEMA.TABLE [--type COLUMN=TYPE]...`

Append the CSV to `resources` in `datapackage.json`. Repeat `--type` for each override. FDL writes explicit and inferred types to `schema.fields`. Duplicate table names fail. To change a source, edit its existing entry.

## fdl build

Merge [optional table descriptions](/guides/metadata) into the release descriptor. Conflicting definitions stop the build.

Validate sources and locked dependencies. Verify every table before replacing the previous build. Local builds use `dist/`. A [remote build](/reference/storage) can stage data in the destination store. A failed build preserves the previous output. A rebuild uses the recorded types.

## fdl sql

`fdl sql QUERY`

Run one read-only query against the last successful build and installed packages. Use `schema.table` locally and `alias.schema.table` for a dependency. Quote each identifier separately. Installed tables work without a local build. Unknown or ambiguous names fail.

## fdl preview

Print a loopback URL and serve the same tables as `fdl sql` read-only until interrupted. Access is local to the machine.

## fdl push

`fdl push PREFIX`

Publish the verified build at `PREFIX/VERSION/`. Skip uploads of verified identical objects at the destination. Include the package directory in the prefix. Identical retries succeed. Conflicting bytes require a new version. Access settings and registry entries stay unchanged. See [distribution](/guides/share).

## fdl install

`fdl install DESCRIPTOR --as ALIAS`

Bind a local descriptor or HTTPS URL to an unused SQL alias. Verify the dependency graph and retain verified local files by digest under `.fdl/`. Record the selection in [datapackage.lock](/spec/lock).

## fdl update

`fdl update ALIAS --from DESCRIPTOR`

Replace an installed selection explicitly. A missing alias fails. Other roots keep their versions. See [dependency management](/guides/dependencies).

## Exit status

Success returns zero. Failure returns a nonzero status and reports the cause on standard error. Distinguish bad configuration, missing input, unsupported features, denied access, integrity failure and release conflicts. A failed query never counts as an empty result.
