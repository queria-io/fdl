---
title: Static database projects
description: The authoring files, release contents, dependency resolution and failure behavior of FDL projects.
---

This specification defines the contract between project authors, builders and readers. A **project** contains the inputs and instructions for a build. A **release** fixes the data and metadata that readers use together. A **store** holds releases. A registry maps names to releases and is optional.

## Project files

| Path | Owner and lifetime |
| --- | --- |
| `fdl.toml` | Author. Keep the build instructions under version control. |
| `datapackage.lock` | Consumer. Keep exact dependency selections under version control. Omit it when there are no dependencies. |
| `.fdl/` | Local installation state, caches and staging. Exclude from distribution. |
| `dist/` | Builder. Contains one complete release. Readers must not need access to the project directory. |

`fdl init NAME` creates a new directory named `NAME` containing `fdl.toml` with package name `NAME` and initial version `1.0.0`. It refuses an existing destination. Other project commands use the current directory as the project root. Local operations must work without a registry login.

```toml
[package]
name = "places"
version = "1.0.0"

[[tables]]
name = "main.places"
source = "data/places.csv"
format = "csv"

[tables.columns]
postal_code = "string"
town = "string"
```

- `package.name`, aliases, schema and table components match `^[a-z_][a-z0-9_]*$`. A table name has exactly two components separated by a dot. A version is a nonempty release label restricted to ASCII letters, digits, dots, underscores and hyphens, beginning with a letter or digit. Compare labels exactly.
- `fdl add PATH --table SCHEMA.TABLE [--type COLUMN=TYPE]` records a source relative to the project root. A repeated table name is an error. The CSV importer reads UTF-8 with a header, rejects duplicate column names and preserves column order. Explicit types take precedence over inferred types. Record the resulting types in the file. A build must use them without inferring them again.
- The CSV importer must support `string`, `integer`, `number` and `boolean` as UTF-8 text, signed 64-bit integers, 64-bit floating point values and booleans. Preserve string whitespace and leading zeros. Treat an unquoted empty field as null and a quoted empty field as an empty string. Reject conversion errors with the source, row and column. Never infer uniqueness from the input.

## Build and query

`fdl build` validates the declared inputs and locked dependencies, then stages the output. A portable table has one Parquet resource. The builder must preserve row multiplicity, column order, types and nulls. Table row order is unspecified. Empty tables retain their columns. Use a unique relative path per resource. The single-table example uses `places.parquet`.

The release root contains a [Data Package](https://datapackage.org/standard/data-package/) descriptor named `datapackage.json`. It contains `name`, `version` and a nonempty `resources` array. Each portable table declares `name` (`schema.table`), `type` (`table`), `format` (`parquet`), `path` and `hash`. A hash is `sha256:` plus 64 lowercase hexadecimal digits over the original file bytes. If present, `bytes` must match the file length. Preserve declared sources and license scope. Do not include credentials, working catalogs or build scripts.

Resolve each file relative to the descriptor. Reject absolute local paths, empty path components, `.` and `..` segments before normalization, and any escape through decoding or symlinks. Reject duplicate JSON keys, duplicate resource names and conflicting schema declarations. A client must distinguish a verified descriptor from a verified file. Partial reads alone do not establish a whole-file digest.

Only expose the new output after all resources pass verification. Failed builds leave the previous output usable. A repeated build with unchanged inputs may reuse identical files. A different result under an already released name and version is a conflict.

`fdl sql QUERY` reads the last successful local build and installed dependencies, without running a build. Resolve local tables as `schema.table` and installed tables as `alias.schema.table`. A project with only installed dependencies needs no local build. Quote the components independently. Reject ambiguous or missing names. `fdl preview` opens the same data read-only on loopback and prints its URL. Neither command publishes data.

## Install and update

`fdl install DESCRIPTOR --as ALIAS` binds a release. Resolve a local path from the consumer project. For local inputs, verify and retain the files under `.fdl/` by digest before replacing the lock. A later change to the input directory must not alter the installed data.

`datapackage.lock` records the root aliases and the complete graph of releases. Each selection fixes the publisher context, package name, version, descriptor location and the SHA-256 of the exact descriptor bytes. Use a project-local identity for unregistered local sources. Resolve transitive pins from the selected descriptors. Never execute dependency build instructions. Reject cycles, alias conflicts and conflicting hashes for one release identity.

`fdl update ALIAS --from DESCRIPTOR` checks a replacement for the selected root. Only replace the lock after verifying the complete new graph. Keep unrelated roots fixed. Failure must leave the previous lock usable. A missing or withdrawn release is an error. Do not fall back to the latest release. A lock cannot guarantee that a remote host retains a file.

## Distribute and recover

`fdl push PREFIX` writes a verified release to `PREFIX/VERSION/`. The caller chooses the package prefix. Upload immutable files before creating `datapackage.json` conditionally. The descriptor is the publication boundary for that URL. Never overwrite a different object at the same path. Retry identical writes safely. A failed upload must not invalidate an earlier release. Uploading must not alter access permissions or register a name.

Where a host maintains a latest pointer, switch it conditionally after publication. A reader resolves it once per session. Roll back by pointing to a retained release. Cleanup must protect every object reachable from retained releases, including shared files and indexes. An index belongs to a particular table state. Never use a stale index to answer a query.

A command exits with zero on success and a nonzero status on failure. Write diagnostics to standard error. Distinguish configuration errors, missing inputs, unsupported features, access denial, failed integrity checks and publication conflicts. Never replace a failed read with an empty result.

See [Build and share a static database](/guides/static-database) for a complete example.
