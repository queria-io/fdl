# CHANGELOG


## cli-v0.60.1

- Performance: parallelize REST namespace writes and reduce hashing and startup overhead (#294)

## cli-v0.60.0

- Feature: publish a pinned DuckLake catalog sharing Iceberg data files (#295)

## cli-v0.59.0

- Feature: publish to token-authenticated S3 gateways and resume interrupted releases (#292)

## cli-v0.58.0

- Breaking change: publish file resources in Iceberg and protect their contents on expiration (#290)

## cli-v0.57.1

- Fix: guide dependency replacement and verify private reads and recovery (#288)

## cli-v0.57.0

Read private HTTP(S) dependencies directly from `fdl sql`, `fdl duckdb`, Python and dbt-duckdb without running `fdl mirror`. Set `FDL_DEP_<ALIAS>_TOKEN` or configure headers for the dataset URL in `credentials.toml`. Keep the credentials available during installation and queries.

FDL verifies the pinned metadata and fetches Parquet ranges on demand. It rejects data file redirects. The DuckDB CLI uses temporary loopback URLs for private files. Keep those URLs private until the shell exits. If local listeners are disabled, use `fdl sql` or `fdl.connect()`.

The package and lock formats are unchanged.

## cli-v0.56.1

When DuckDB runs out of memory while checking a primary or unique key, FDL now retries the check in smaller groups. Equal keys stay together, so the check still detects duplicates across the entire table. Tables that fit in memory keep the single scan. If a group still exceeds the memory limit after three splits, the check fails with the original type of memory error.

## cli-v0.56.0

This release changes the CLI and the published package format. Upgrade readers and stop older writers before migrating an existing host.

- Use `fdl add` and `fdl remove` for local tables. Use `fdl install`, `fdl uninstall` and `fdl update` for dependencies. Replace `fdl lock --verify` with `fdl install --frozen`.
- Resolve dependencies by package name or URL. Verify existing format 1 dependency locks without changing their pins. Use `dependencies` and format 2 locks for new projects.
- Build working tables in DuckLake. Use `fdl sql`, `fdl duckdb`, Python or `fdl run` with pinned inputs. Publish named files with or without tables.
- Import literal filenames and preserve column values inside partition-style directories. A missing trailing slash in a declared URL no longer invalidates an unchanged dependency pin.
- Read table data through a fixed Iceberg catalog. Keep recovery metadata separate. Profiles are opt-in. The public index uses the release number as the name of each new entry.
- Use [the migration guide](https://fdl.queria.io/publishing/migrating-release-history) to preserve a verified release history and publish a complete snapshot at the next major. CLI 0.55.0 cannot consume mixed histories. Keep the old release records and writer checkpoints.

[Quick start](https://fdl.queria.io/introduction/quick-start) · [日本語](https://fdl.queria.io/ja/introduction/quick-start)


## cli-v0.55.0 (2027-01-01)

- Stream S3 objects during SHA-256 verification. For initial DuckLake commits, set `FDL_SCAN_TEMP_DIR` to reuse downloaded files for key checks and profiles when the entire input can be staged.
- Use `FDL_SCAN_MEMORY_MIB` to budget DuckDB buffers for scan connections. Smaller budgets can require more temporary disk space. The process can use more memory than the buffer budget.
- Group numeric profile values before converting them to text and limit the memory used to select duplicate key examples.
- Verify both manifest encodings when pushing an existing release.


## cli-v0.54.0 (2027-01-01)

Use `fdl mirror URL DIRECTORY` to download a published dataset for offline Iceberg queries. Choose a release with `--version` and space requests with `--interval-ms`. Repeat the command to reuse verified files and resume an interrupted download. Start with an empty directory when switching from another mirror tool.


## cli-v0.53.0 (2027-01-01)

Python writers can now use `fdl.build.start`, `same_contents` and `freeze` to prepare a SQLite DuckLake workspace, compare snapshots and produce a DuckDB catalog for the next commit. New files stay local while the build reads previously published files from the host.


## cli-v0.52.0 (2027-01-01)

The command is a Python package again. It needs Python 3.11 or later and runs on Linux, macOS and Windows from one wheel. The commands and the published files stay compatible with 0.51.0.

- `fdl commit`, `fdl push` and `fdl publish` rebuild a missing local catalog from the published commit.
- A URL with `.` or `..` segments is refused as a dependency and never receives a credential.
- Finish a push with the version that started it.


## cli-v0.51.0 (2026-12-31)

The first stable release that publishes Iceberg metadata. See [Moving from FDL 0.50.x](https://fdl.queria.io/guides/migrating-from-v1).


## v0.50.2 (2026-12-27)

### Bug Fixes

- **s3**: Send objects with a plain PUT that proxies can pass on
  ([`695d1e7`](https://github.com/queria-io/fdl/commit/695d1e73fd6c43e5023126ded0837c6e83f522cb))


## v0.50.1 (2026-12-26)

### Bug Fixes

- **withdraw**: Finish a withdrawal that stopped half way, and delete from S3 in parallel
  ([#189](https://github.com/queria-io/fdl/pull/189),
  [`8a69707`](https://github.com/queria-io/fdl/commit/8a697077351d94fd581905c16bcb16f28f4582b2))

### Chores

- Name the author and the contributors in LICENSE
  ([#190](https://github.com/queria-io/fdl/pull/190),
  [`2bbadd5`](https://github.com/queria-io/fdl/commit/2bbadd57bc978c205fded1a30529965c4bcae061))


## v0.50.0 (2026-12-26)

### Bug Fixes

- Require DuckDB 1.5.5 or later ([#180](https://github.com/queria-io/fdl/pull/180),
  [`46daa9a`](https://github.com/queria-io/fdl/commit/46daa9a5f456fef60fd9708c0896a5a1b6e807c1))

### Chores

- **deps**: Refresh the locked Python and docs dependencies
  ([#174](https://github.com/queria-io/fdl/pull/174),
  [`1a62d64`](https://github.com/queria-io/fdl/commit/1a62d6436b35b0f9594495c0a3f6f4b5f0990d69))

### Documentation

- Check primary keys when committing
  ([`9de8bd4`](https://github.com/queria-io/fdl/commit/9de8bd49f4bf64b690354d9699c2e7f4596fd926))

- Correct CONTRIBUTING and add a page comparing FDL with other tools
  ([#119](https://github.com/queria-io/fdl/pull/119),
  [`28eaccd`](https://github.com/queria-io/fdl/commit/28eaccd91e24044d72732cb528c925fc8ddc1acb))

CONTRIBUTING described manual releases and a Zensical site. Releases run on every push to main, and
  the site is built with Blume. The project structure now lists mirror.py, config.py and cases/.

The new Concepts page compares FDL with DuckLake on its own, Apache Iceberg, Delta Lake, Nessie,
  lakeFS and Dolt, says when each is the better choice, and lists where FDL is weaker. Japanese
  counterpart included.

Co-authored-by: Claude <noreply@anthropic.com>

- Distribute the files that tables name like documents
  ([`f2e1cf1`](https://github.com/queria-io/fdl/commit/f2e1cf17e5c6d61f466db03d9019f409fc2645fa))

- Name the JavaScript reader's current package and the version that reads this layout
  ([`b97c324`](https://github.com/queria-io/fdl/commit/b97c3249067c0c5e445660c74c8ea7a9564d9f4b))

- Record fdl log and fdl url in the design of FDL v2
  ([`4743283`](https://github.com/queria-io/fdl/commit/4743283d0e3d092d7b77f324930ab29fe06e932e))

- Record FDL v2 design decisions and overview ([#126](https://github.com/queria-io/fdl/pull/126),
  [`e315e22`](https://github.com/queria-io/fdl/commit/e315e225a38e36c8385b9d6035a9e900ff849c0e))

* docs: record FDL v2 design decisions

* docs: clarify open questions and reader requirements in FDL v2 decisions

* docs: record the decision on profiles and search indexes

* docs: record lifecycle, versioning and host decisions

* docs: record layout by commit and federation decisions

* docs: add optional registry ping to federation decision

* docs: add FDL v2 design overview

* docs: place commit manifests at the host root

* docs: record goals, adopted standards and implementation conventions for FDL v2

* docs: point agents to the v2 design and record how deleted rows are distributed

* docs: list data files only in fdl:files

* docs: record how JSON and geometry columns are distributed

* docs(design): take descriptions as tabledoc JSON (#27)

* docs(design): build _meta from descriptions (#28)

* docs(design): make tabledoc part of FDL (#29)

* docs(design): split dataset and table descriptions (#30)

* docs(design): allow language maps in datapackage.json (#31)

* docs(design): name the subject inside description files (#32)

* docs(design): import descriptions from dbt manifest (#33)

* docs(design): conditional version list writes and descriptions in manifests (#34, #35)

* docs(design): record details of reading descriptions (#36)

* docs(design): distribute tables only, not views (#37)

* docs(design): write to S3-compatible stores and check the host manifest on publish (#38, #39)

* docs(design): keep datasets moved from v1 at the same prefix (#40)

* docs(v2): decide name-based reading, static REST catalogs and stable table UUIDs

* docs(v2): add a latest catalog entry point and drop the column name rule

* docs(v2): record layout revisions before release (decision 42)

* docs(v2): record who, when and why in commits and the version list (decision 43)

* docs(v2): keep profiles as content-addressed JSON files (decision 44)

* docs(v2): decide accepted DuckLake input and version retention (decisions 45, 46)

* docs(v2): use the standard created property for the commit time

* docs(v2): say which tables get a profile and how columns are typed

* docs(v2): decide how to go back to a version and withdraw one

* docs(v2): call the mark on a version deprecation and keep withdrawal for deletion

* docs(v2): record how withdrawn data is deleted (decision 48)

* docs(v2): complete publication in FDL, separate description edits and drop _meta (decisions 49 to
  51)

* docs(v2): replace default and deprecate with yank (decision 52)

* docs(v2): go back by publishing a new version (decision 52)

* docs(v2): record which version was restored (decision 52)

* docs(v2): compute differences and make messages optional (decision 53)

* docs(v2): raise the minor version for description changes (decision 54)

* docs(v2): name published versions with tags (decision 55)

* docs(design): add decision 56 on file hashes and complete versions

- Say when an unchecked key is checked
  ([`4260d49`](https://github.com/queria-io/fdl/commit/4260d4967a6527f537dfba0de655ba4861ea6895))

- Say which tools read FDL v1 and which read v2
  ([`befd0e0`](https://github.com/queria-io/fdl/commit/befd0e0813501c431d7a28dd4a967e9dc0b4ecc6))

- Use overrides.prefix for the latest entry point
  ([`8c720f7`](https://github.com/queria-io/fdl/commit/8c720f7f8e54f6314c3a3b4f0eaf78aca07fa7ad))

- Use the usual word for the JavaScript library
  ([`6932870`](https://github.com/queria-io/fdl/commit/6932870e99962b71949f1a0b8c370df7246d3e99))

- **design**: Name versions by their numbers only
  ([`772dd31`](https://github.com/queria-io/fdl/commit/772dd31b00465838932dd60ea3b43da467425d61))

- **design**: Record how a commit names the datasets it was built from
  ([`bd22948`](https://github.com/queria-io/fdl/commit/bd22948b02bb7ffced48f6fbc78bedb6da939ca5))

- **design**: Record keeping the DuckLake catalog, expiring old versions and distributing documents
  ([#150](https://github.com/queria-io/fdl/pull/150),
  [`403c6ba`](https://github.com/queria-io/fdl/commit/403c6babbf7d7cb7b8ec9d9c5455634023a4ee82))

* docs(design): record keeping the DuckLake catalog and expiring old versions

* docs(design): say what the copy of the catalog publishes

* docs: record how documents are distributed

- **design**: Record publications instead of copying the version list
  ([`ae44ca9`](https://github.com/queria-io/fdl/commit/ae44ca9f8ca1c1036822a551afbe002d1d4e713d))

- **design**: Say that versions have no names besides their numbers
  ([`f3f3560`](https://github.com/queria-io/fdl/commit/f3f3560a0c3823e050076ebbd1efedcdb6ad48f1))

- **design**: Say which decisions the record of upstreams extends
  ([`5cab5d4`](https://github.com/queria-io/fdl/commit/5cab5d43664781584ea91b240631ec0bea9a2892))

### Features

- Add --version and -h, and say what is wrong instead of printing a traceback
  ([`047b7cb`](https://github.com/queria-io/fdl/commit/047b7cb7f24731d344bc7fb447819bd3c334a092))


## v0.49.1 (2026-12-13)

### Bug Fixes

- Send FDL_TOKEN only to datasets named on the command line
  ([#117](https://github.com/queria-io/fdl/pull/117),
  [`84b1a9f`](https://github.com/queria-io/fdl/commit/84b1a9f854f2fa46db48220a529eaca17776583f))


## v0.49.0 (2026-12-13)

### Features

- Settle points to fix before 1.0 in the specification
  ([#115](https://github.com/queria-io/fdl/pull/115),
  [`6f658d8`](https://github.com/queria-io/fdl/commit/6f658d8e4ddd14f86483c5fa8ab094738f71b600))


## v0.48.1 (2026-12-13)

### Bug Fixes

- Copy only DuckLake's tables from a catalog, and keep tables.json paths in tables/
  ([#116](https://github.com/queria-io/fdl/pull/116),
  [`c0ab0b5`](https://github.com/queria-io/fdl/commit/c0ab0b52b4b22fc5ed56293dfe27fb98436af69e))


## v0.48.0 (2026-12-13)

### Features

- Keep data files under tables/ and drop data_dir
  ([#114](https://github.com/queria-io/fdl/pull/114),
  [`83c0c5e`](https://github.com/queria-io/fdl/commit/83c0c5e28fad2645fdbed197069ee596ba51a043))

fdl.json holds only the version of the format. Data files are always under tables/, so there is no
  data_dir to read, check or change, and writers no longer remember the one they cloned with.

BREAKING CHANGE: fdl.json no longer has data_dir; readers ignore it and read tables/. A dataset
  whose data files are elsewhere must move them under tables/ first. `fdl init --data-dir` and
  cases/data-dir.json are gone.

### Breaking Changes

- Fdl.json no longer has data_dir; readers ignore it and read tables/. A dataset whose data files
  are elsewhere must move them under tables/ first. `fdl init --data-dir` and cases/data-dir.json
  are gone.


## v0.47.0 (2026-12-10)

### Bug Fixes

- **url**: Stop printing storage credentials in attach SQL
  ([#113](https://github.com/queria-io/fdl/pull/113),
  [`9728b1a`](https://github.com/queria-io/fdl/commit/9728b1ad22b1c7e775bcbe44335569522f9d87f9))

BREAKING CHANGE: Configure credentials in the DuckDB session before running ATTACH SQL for
  authenticated datasets.

### Breaking Changes

- **url**: Configure credentials in the DuckDB session before running ATTACH SQL for authenticated
  datasets.


## v0.46.0 (2026-12-10)

### Features

- Remove request refs and the ducklake.duckdb alias from the specification
  ([#112](https://github.com/queria-io/fdl/pull/112),
  [`f8581f4`](https://github.com/queria-io/fdl/commit/f8581f43eef8ee0c9b2aa199265b72e3286b163b))

* feat!: FDL 1.0

The specification is 1.0, no longer a draft. 0.1 was its draft and has the same form, so readers
  read it as 1.0. A minor version adds what readers can ignore; a major one changes what they
  cannot.

Request refs (refs/requests/) and the old metadata URL <root>/ducklake.duckdb are gone from the
  specification.

BREAKING CHANGE: fdl writes "fdl": "1.0", which readers before 1.0 refuse, and no longer takes
  refs/requests/ names.

* revert: keep the specification at 0.1 (draft)

The version number moves to 1.0 when the maintainer decides; this PR keeps only the removals.

### Breaking Changes

- Fdl writes "fdl": "1.0", which readers before 1.0 refuse, and no longer takes refs/requests/
  names.


## v0.45.1 (2026-12-07)

### Bug Fixes

- **mirror**: Try a file again after a timeout, a dropped connection, 429 or 5xx
  ([#111](https://github.com/queria-io/fdl/pull/111),
  [`4a7eef2`](https://github.com/queria-io/fdl/commit/4a7eef27d5795e78323cc5fcba448ba7e3c45b44))

### Documentation

- **ja**: Say コピー instead of 写す ([#110](https://github.com/queria-io/fdl/pull/110),
  [`ddb8369`](https://github.com/queria-io/fdl/commit/ddb8369e506da0b21c09ec8c52e2f481a2d9c677))


## v0.45.0 (2026-12-07)

### Features

- Add fdl mirror to copy a dataset to your own store
  ([#109](https://github.com/queria-io/fdl/pull/109),
  [`86fcd8b`](https://github.com/queria-io/fdl/commit/86fcd8b4f1bb0a076fb1a8833bfec8ffe3de9316))


## v0.44.1 (2026-11-28)

### Bug Fixes

- Fewer requests in fdl merge and fdl push ([#108](https://github.com/queria-io/fdl/pull/108),
  [`522dd95`](https://github.com/queria-io/fdl/commit/522dd95e4b04a7c09ec3692f55d720c959106cab))

* fix(merge): read only the versions between the two when one is behind the other

fdl merge found the merge base by reading every version back to the first, for both sides. When one
  side is behind the other by first parent (a fast-forward, or nothing to merge), it is the only
  base: walk the first parents from the newer one and stop below the older one's seq.

* fix(push): look only for the data files the ref lacks, and send profiles several at a time

A push listed the whole data_dir to check the data files the metadata names, so it took longer the
  more files the dataset keeps. The version the ref holds is live, so its data files are there: only
  the others are looked for, with HEAD. Uploads of the data files without a batch host, the reads of
  the parent's profiles a push keeps, and the uploads of the profiles now run eight at a time.

* fix(push): address review findings

- merge_bases reads each version once, sharing what the walks read - a push with no tables.json of
  the ref's version to go by, and a push to a store that holds the data files itself, check them
  with one listing; a store over HTTP checks only the files the ref lacks, with HEAD - no listing
  when nothing is left to check, no HEAD before each PUT - the first failed request cancels the ones
  not started yet


## v0.44.0 (2026-11-26)

### Features

- Replace fdl declare with fdl table and fdl dependency add/remove/list
  ([#107](https://github.com/queria-io/fdl/pull/107),
  [`6171a76`](https://github.com/queria-io/fdl/commit/6171a76aa53c81886efa771d8af877494d04f106))


## v0.43.0 (2026-11-26)

### Bug Fixes

- Keep a dependency's recorded version when it cannot be read, and read HEAD when it is gone
  ([#106](https://github.com/queria-io/fdl/pull/106),
  [`0c6ec83`](https://github.com/queria-io/fdl/commit/0c6ec8356818936135d99bdde1b1e5b10e059d4f))

* feat!: fdl commit records the version of each dependency it bound the views against

Each commit reads the version a dependency's HEAD holds, binds the views against it and writes its
  ID as dependencies[name].version in tables.json. Working declarations hold only the url, so a pin
  never carries over a clone or a merge.

BREAKING CHANGE: fdl declare dependency no longer takes --version.

* fix: keep the parent's dependency version when the dependency cannot be read

Also document Facts.declared(), how a revert binds dependencies, and that fdl status does not show a
  dependency whose default branch moved.

* docs: read HEAD when a dependency's recorded version is gone

* test: an unreadable dependency makes no version when nothing else changed

### Breaking Changes

- Fdl declare dependency no longer takes --version.


## v0.42.0 (2026-11-26)

### Features

- Fdl commit records the version of each dependency it bound the views against
  ([#105](https://github.com/queria-io/fdl/pull/105),
  [`a9d4e06`](https://github.com/queria-io/fdl/commit/a9d4e06c5d990f8fa157852c8eff6b9074fa5e5d))

Each commit reads the version a dependency's HEAD holds, binds the views against it and writes its
  ID as dependencies[name].version in tables.json. Working declarations hold only the url, so a pin
  never carries over a clone or a merge.

BREAKING CHANGE: fdl declare dependency no longer takes --version.

### Breaking Changes

- Fdl declare dependency no longer takes --version.


## v0.41.0 (2026-11-26)

### Features

- Follow HEAD as the default branch ([#104](https://github.com/queria-io/fdl/pull/104),
  [`908a234`](https://github.com/queria-io/fdl/commit/908a23427495209271bece9611b9b69bb77812dc))

* feat: follow HEAD as the default branch

The default branch is the branch HEAD names. fdl clone builds on it when no branch is given, fdl
  profile profiles it, fdl expire keeps the merge bases with it, and a view's dependency without a
  version reads it. The spec says how a host moves HEAD.

* fix: refuse a HEAD that names no branch, and let push default to the default branch


## v0.40.0 (2026-11-26)

### Features

- Push shows the warnings a host answers with ([#103](https://github.com/queria-io/fdl/pull/103),
  [`71db3d3`](https://github.com/queria-io/fdl/commit/71db3d3e6f2656c097d8f115b40c69cc23ac976d))


## v0.39.2 (2026-11-25)

### Bug Fixes

- Count every changed table before reading rows, and ask for the token again in commit
  ([#100](https://github.com/queria-io/fdl/pull/100),
  [`0f0d9a6`](https://github.com/queria-io/fdl/commit/0f0d9a683047030e130799bd1b8f1758d7352e7f))


## v0.39.1 (2026-11-23)

### Bug Fixes

- Send a request to an HTTP host again after a 429 ([#99](https://github.com/queria-io/fdl/pull/99),
  [`45ccc47`](https://github.com/queria-io/fdl/commit/45ccc4710071b1d42034d40fe7c60bbe0848a862))


## v0.39.0 (2026-11-23)

### Features

- Stop writing the path of a version's metadata and tables.json
  ([#97](https://github.com/queria-io/fdl/pull/97),
  [`91d8021`](https://github.com/queria-io/fdl/commit/91d80210f7112280a3a6e0e1f36e15510962e1e5))

The files of a version have fixed names, metadata.db and tables.json, and readers open those names.
  The record no longer names them.


## v0.38.0 (2026-11-23)

### Features

- Read a version's metadata and tables.json at their fixed names
  ([#96](https://github.com/queria-io/fdl/pull/96),
  [`cd23c84`](https://github.com/queria-io/fdl/commit/cd23c8413e3c7fcdee567e20ca655a1610436b6a))

The files of a version are always metadata.db and tables.json in its folder. fdl opens those names
  and no longer reads metadata.path or tables.path from version.json. It still writes them, for
  readers that look the files up by them.


## v0.37.0 (2026-11-23)

### Bug Fixes

- Give column statistics to emptied tables and report fill errors
  ([#94](https://github.com/queria-io/fdl/pull/94),
  [`ae2b574`](https://github.com/queria-io/fdl/commit/ae2b574b47bd2e377a137e8ffda5ed5eef65dbd2))

### Features

- Drop id from fdl.json, and match the spec to what hosts check
  ([#95](https://github.com/queria-io/fdl/pull/95),
  [`ea386e1`](https://github.com/queria-io/fdl/commit/ea386e1e603b32f4f519f0f8df67f5e542b634b9))


## v0.36.0 (2026-11-23)

### Bug Fixes

- Give column statistics to tables DuckDB 2.0 left without them
  ([#93](https://github.com/queria-io/fdl/pull/93),
  [`c2ed333`](https://github.com/queria-io/fdl/commit/c2ed3333ce447cc29204ef5b4f81ba85ee8b8fda))

* docs(spec)!: define the _fdl schema and list views in files.json

Primary keys, assets, catalogs and profile settings move from DuckLake tags to ordinary tables in
  the reserved schema _fdl, together with the descriptions of the dataset, its schemas, tables and
  columns, its files and attributes for other readers. files.json gains views (sql and columns) and
  catalogs. Tags and dataset.json are kept only as the form of earlier versions.

BREAKING CHANGE: writers no longer write fdl. tags; they write _fdl.

* docs(spec): close gaps in the _fdl schema rules

Treat sha256 of _fdl.files as an asset column, keep _fdl rows in step with renames, check merge
  results, keep a commit from a tags-only version empty when nothing changed, and refuse primary_key
  and asset on views.

* docs(spec): name _fdl keywords topics

* docs(spec): drop topics from _fdl

* docs(spec): let fdl-cli write _fdl

* docs(spec): leave reader-specific columns to _fdl.attributes

License flags, the column entity, and the build tool's materialized and source_path are for
  particular readers, so they go to attributes.

* docs(spec)!: keep FDL's tables beside DuckLake's and merge by cells

The tables FDL reads move out of a DuckLake schema into plain fdl_ tables in the metadata file,
  beside DuckLake's own, with a copy in fdl_tables.json. files.json lists DuckLake tables only.
  Tables, the fdl_ ones among them, merge cell by cell. A view's sql keeps {DUCKLAKE_CATALOG}, which
  a reader replaces.

* docs(spec): return to main's spec before the declarations rewrite

* docs(spec)!: declare keys, assets and profiles in tables.json and merge by cells

- files.json becomes tables.json, required in every version: tables with their files and columns,
  views with their SQL and columns, and the declarations FDL reads (primary_key, assets, profile,
  datasets) - a commit carries the parent's declarations over; tags and files.json are read only
  from earlier versions - views read other datasets by the names in datasets, optionally at a fixed
  version - every table merges three-way cell by cell (primary key x column) - the spec calls a
  repository a dataset

* docs(spec)!: drop earlier version formats and rename datasets to dependencies

- every live version has tables.json; the spec no longer describes files.json, fdl. tags,
  dataset.json, tree.json, objects/, inputs, ducklake.duckdb or metadata with earlier snapshots.
  Existing datasets are migrated to the current layout before readers drop them - the declaration of
  the other datasets views read is dependencies

* docs(spec): write view SQL in tables.json without DuckLake's catalog placeholder

* docs(spec): close gaps in cell merges, dependencies and push checks

* docs: say the format may change before 1.0 and fdl migrate moves datasets

* docs: remove the stability page

* docs(spec): merge rows of tables without a primary key as a multiset

* docs(spec): settle merges across primary key changes, rebuilt tables and dependency names

* docs(spec)!: rename collection cases to gc cases and retention cases to expire cases

* chore: remove the one-off tables.json migration script

Every dataset on the hosted store has been migrated, so the script and its tests are no longer
  needed.

* fix: refuse to make a version DuckLake cannot open

A frozen metadata can hold table statistics without column statistics, and DuckLake then fails to
  list its tables with an internal error. Open the copy a version is made of and stop before it can
  be pushed.

* fix: state the open check in the writing spec and keep its message safe

Name the refusal in the spec's freezing list (English and Japanese), and take the error's first line
  without failing on an empty message.

* fix: refuse tables with no column statistics on every DuckDB version

DuckDB 2.0 lists a table that has table statistics but no column statistics, while DuckDB 1.5 fails
  with an internal error. Check the catalog rows before attaching, so the writer refuses such
  metadata on both versions, and cover the attach check with a catalog that has no columns.

* fix: report catalog read errors and schema-qualified names in check_opens

* fix: give column statistics to tables DuckDB 2.0 left without them

DuckDB 2.0 removes all column statistics of a table when a delete leaves one of its data files
  without rows, and DuckDB 1.5 then fails to list the tables. When freezing, give each such table a
  column statistic per column of its live data files, with the null and NaN flags of those files and
  no minimum or maximum, instead of refusing the version.

### Continuous Integration

- Release on every push to main ([#92](https://github.com/queria-io/fdl/pull/92),
  [`689724e`](https://github.com/queria-io/fdl/commit/689724e1295e29f87b4afc5ed5a8b76be4b3b48b))

### Features

- Drop annotations from version.json and point docs at tables/
  ([#91](https://github.com/queria-io/fdl/pull/91),
  [`c691eb6`](https://github.com/queria-io/fdl/commit/c691eb68e85ea07805395fe0fb99f98937179ca4))

* feat!: drop annotations from version.json and point docs at tables/

A version no longer has an `annotations` object. A tool that records how a version was made adds
  trailers at the end of `message`, as Git does (`Built-From: <commit>`). `repo.commit` and
  `repo.record` lose the `annotations` argument. Readers ignore the key in versions written before.

The docs, README and examples now use the default data_dir `tables/` instead of `data/`, and two
  docstrings name version.json's `metadata` instead of the old catalog fields.

BREAKING CHANGE: `annotations` is removed from version.json and from the `commit` and `record`
  functions.

* fix: address review on dropping annotations

Withdrawal also drops matching annotations entries in records written by an earlier fdl. fdl log and
  fdl show indent every line of a message so trailers stay with their version. Add a test that such
  a record still reads.

### Breaking Changes

- `annotations` is removed from version.json and from the `commit` and `record` functions.

- Writers no longer write fdl. tags; they write _fdl.


## v0.35.0 (2026-11-23)

### Bug Fixes

- Refuse tables with no column statistics on every DuckDB version
  ([#89](https://github.com/queria-io/fdl/pull/89),
  [`d9a0d77`](https://github.com/queria-io/fdl/commit/d9a0d7796096b6f37226626823096d592c1ca342))

* docs(spec)!: define the _fdl schema and list views in files.json

Primary keys, assets, catalogs and profile settings move from DuckLake tags to ordinary tables in
  the reserved schema _fdl, together with the descriptions of the dataset, its schemas, tables and
  columns, its files and attributes for other readers. files.json gains views (sql and columns) and
  catalogs. Tags and dataset.json are kept only as the form of earlier versions.

BREAKING CHANGE: writers no longer write fdl. tags; they write _fdl.

* docs(spec): close gaps in the _fdl schema rules

Treat sha256 of _fdl.files as an asset column, keep _fdl rows in step with renames, check merge
  results, keep a commit from a tags-only version empty when nothing changed, and refuse primary_key
  and asset on views.

* docs(spec): name _fdl keywords topics

* docs(spec): drop topics from _fdl

* docs(spec): let fdl-cli write _fdl

* docs(spec): leave reader-specific columns to _fdl.attributes

License flags, the column entity, and the build tool's materialized and source_path are for
  particular readers, so they go to attributes.

* docs(spec)!: keep FDL's tables beside DuckLake's and merge by cells

The tables FDL reads move out of a DuckLake schema into plain fdl_ tables in the metadata file,
  beside DuckLake's own, with a copy in fdl_tables.json. files.json lists DuckLake tables only.
  Tables, the fdl_ ones among them, merge cell by cell. A view's sql keeps {DUCKLAKE_CATALOG}, which
  a reader replaces.

* docs(spec): return to main's spec before the declarations rewrite

* docs(spec)!: declare keys, assets and profiles in tables.json and merge by cells

- files.json becomes tables.json, required in every version: tables with their files and columns,
  views with their SQL and columns, and the declarations FDL reads (primary_key, assets, profile,
  datasets) - a commit carries the parent's declarations over; tags and files.json are read only
  from earlier versions - views read other datasets by the names in datasets, optionally at a fixed
  version - every table merges three-way cell by cell (primary key x column) - the spec calls a
  repository a dataset

* docs(spec)!: drop earlier version formats and rename datasets to dependencies

- every live version has tables.json; the spec no longer describes files.json, fdl. tags,
  dataset.json, tree.json, objects/, inputs, ducklake.duckdb or metadata with earlier snapshots.
  Existing datasets are migrated to the current layout before readers drop them - the declaration of
  the other datasets views read is dependencies

* docs(spec): write view SQL in tables.json without DuckLake's catalog placeholder

* docs(spec): close gaps in cell merges, dependencies and push checks

* docs: say the format may change before 1.0 and fdl migrate moves datasets

* docs: remove the stability page

* docs(spec): merge rows of tables without a primary key as a multiset

* docs(spec): settle merges across primary key changes, rebuilt tables and dependency names

* docs(spec)!: rename collection cases to gc cases and retention cases to expire cases

* chore: remove the one-off tables.json migration script

Every dataset on the hosted store has been migrated, so the script and its tests are no longer
  needed.

* fix: refuse to make a version DuckLake cannot open

A frozen metadata can hold table statistics without column statistics, and DuckLake then fails to
  list its tables with an internal error. Open the copy a version is made of and stop before it can
  be pushed.

* fix: state the open check in the writing spec and keep its message safe

Name the refusal in the spec's freezing list (English and Japanese), and take the error's first line
  without failing on an empty message.

* fix: refuse tables with no column statistics on every DuckDB version

DuckDB 2.0 lists a table that has table statistics but no column statistics, while DuckDB 1.5 fails
  with an internal error. Check the catalog rows before attaching, so the writer refuses such
  metadata on both versions, and cover the attach check with a catalog that has no columns.

* fix: report catalog read errors and schema-qualified names in check_opens

- Refuse to make a version DuckLake cannot open ([#88](https://github.com/queria-io/fdl/pull/88),
  [`a56c4f5`](https://github.com/queria-io/fdl/commit/a56c4f52a79ae318d9ae00083b85dee2d41bceab))

* docs(spec)!: define the _fdl schema and list views in files.json

Primary keys, assets, catalogs and profile settings move from DuckLake tags to ordinary tables in
  the reserved schema _fdl, together with the descriptions of the dataset, its schemas, tables and
  columns, its files and attributes for other readers. files.json gains views (sql and columns) and
  catalogs. Tags and dataset.json are kept only as the form of earlier versions.

BREAKING CHANGE: writers no longer write fdl. tags; they write _fdl.

* docs(spec): close gaps in the _fdl schema rules

Treat sha256 of _fdl.files as an asset column, keep _fdl rows in step with renames, check merge
  results, keep a commit from a tags-only version empty when nothing changed, and refuse primary_key
  and asset on views.

* docs(spec): name _fdl keywords topics

* docs(spec): drop topics from _fdl

* docs(spec): let fdl-cli write _fdl

* docs(spec): leave reader-specific columns to _fdl.attributes

License flags, the column entity, and the build tool's materialized and source_path are for
  particular readers, so they go to attributes.

* docs(spec)!: keep FDL's tables beside DuckLake's and merge by cells

The tables FDL reads move out of a DuckLake schema into plain fdl_ tables in the metadata file,
  beside DuckLake's own, with a copy in fdl_tables.json. files.json lists DuckLake tables only.
  Tables, the fdl_ ones among them, merge cell by cell. A view's sql keeps {DUCKLAKE_CATALOG}, which
  a reader replaces.

* docs(spec): return to main's spec before the declarations rewrite

* docs(spec)!: declare keys, assets and profiles in tables.json and merge by cells

- files.json becomes tables.json, required in every version: tables with their files and columns,
  views with their SQL and columns, and the declarations FDL reads (primary_key, assets, profile,
  datasets) - a commit carries the parent's declarations over; tags and files.json are read only
  from earlier versions - views read other datasets by the names in datasets, optionally at a fixed
  version - every table merges three-way cell by cell (primary key x column) - the spec calls a
  repository a dataset

* docs(spec)!: drop earlier version formats and rename datasets to dependencies

- every live version has tables.json; the spec no longer describes files.json, fdl. tags,
  dataset.json, tree.json, objects/, inputs, ducklake.duckdb or metadata with earlier snapshots.
  Existing datasets are migrated to the current layout before readers drop them - the declaration of
  the other datasets views read is dependencies

* docs(spec): write view SQL in tables.json without DuckLake's catalog placeholder

* docs(spec): close gaps in cell merges, dependencies and push checks

* docs: say the format may change before 1.0 and fdl migrate moves datasets

* docs: remove the stability page

* docs(spec): merge rows of tables without a primary key as a multiset

* docs(spec): settle merges across primary key changes, rebuilt tables and dependency names

* docs(spec)!: rename collection cases to gc cases and retention cases to expire cases

* chore: remove the one-off tables.json migration script

Every dataset on the hosted store has been migrated, so the script and its tests are no longer
  needed.

* fix: refuse to make a version DuckLake cannot open

A frozen metadata can hold table statistics without column statistics, and DuckLake then fails to
  list its tables with an internal error. Open the copy a version is made of and stop before it can
  be pushed.

* fix: state the open check in the writing spec and keep its message safe

Name the refusal in the spec's freezing list (English and Japanese), and take the error's first line
  without failing on an empty message.

### Chores

- Remove the one-off tables.json migration script ([#87](https://github.com/queria-io/fdl/pull/87),
  [`c2a5e1f`](https://github.com/queria-io/fdl/commit/c2a5e1fc26e1e8be1ad607e844eeadc76f854564))

* docs(spec)!: define the _fdl schema and list views in files.json

Primary keys, assets, catalogs and profile settings move from DuckLake tags to ordinary tables in
  the reserved schema _fdl, together with the descriptions of the dataset, its schemas, tables and
  columns, its files and attributes for other readers. files.json gains views (sql and columns) and
  catalogs. Tags and dataset.json are kept only as the form of earlier versions.

BREAKING CHANGE: writers no longer write fdl. tags; they write _fdl.

* docs(spec): close gaps in the _fdl schema rules

Treat sha256 of _fdl.files as an asset column, keep _fdl rows in step with renames, check merge
  results, keep a commit from a tags-only version empty when nothing changed, and refuse primary_key
  and asset on views.

* docs(spec): name _fdl keywords topics

* docs(spec): drop topics from _fdl

* docs(spec): let fdl-cli write _fdl

* docs(spec): leave reader-specific columns to _fdl.attributes

License flags, the column entity, and the build tool's materialized and source_path are for
  particular readers, so they go to attributes.

* docs(spec)!: keep FDL's tables beside DuckLake's and merge by cells

The tables FDL reads move out of a DuckLake schema into plain fdl_ tables in the metadata file,
  beside DuckLake's own, with a copy in fdl_tables.json. files.json lists DuckLake tables only.
  Tables, the fdl_ ones among them, merge cell by cell. A view's sql keeps {DUCKLAKE_CATALOG}, which
  a reader replaces.

* docs(spec): return to main's spec before the declarations rewrite

* docs(spec)!: declare keys, assets and profiles in tables.json and merge by cells

- files.json becomes tables.json, required in every version: tables with their files and columns,
  views with their SQL and columns, and the declarations FDL reads (primary_key, assets, profile,
  datasets) - a commit carries the parent's declarations over; tags and files.json are read only
  from earlier versions - views read other datasets by the names in datasets, optionally at a fixed
  version - every table merges three-way cell by cell (primary key x column) - the spec calls a
  repository a dataset

* docs(spec)!: drop earlier version formats and rename datasets to dependencies

- every live version has tables.json; the spec no longer describes files.json, fdl. tags,
  dataset.json, tree.json, objects/, inputs, ducklake.duckdb or metadata with earlier snapshots.
  Existing datasets are migrated to the current layout before readers drop them - the declaration of
  the other datasets views read is dependencies

* docs(spec): write view SQL in tables.json without DuckLake's catalog placeholder

* docs(spec): close gaps in cell merges, dependencies and push checks

* docs: say the format may change before 1.0 and fdl migrate moves datasets

* docs: remove the stability page

* docs(spec): merge rows of tables without a primary key as a multiset

* docs(spec): settle merges across primary key changes, rebuilt tables and dependency names

* docs(spec)!: rename collection cases to gc cases and retention cases to expire cases

* chore: remove the one-off tables.json migration script

Every dataset on the hosted store has been migrated, so the script and its tests are no longer
  needed.

### Features

- Give the remote, base and data path in fdl status --json
  ([#90](https://github.com/queria-io/fdl/pull/90),
  [`cf8f53e`](https://github.com/queria-io/fdl/commit/cf8f53ec3a9f2e53888c5002d685bb10fa087d38))

Scripts that need where a working metadata file came from and where it writes new data files can
  read them from fdl status --json instead of the files fdl keeps under <working>.fdl/.

### Refactoring

- Call what FDL publishes a dataset, as the specification does
  ([#85](https://github.com/queria-io/fdl/pull/85),
  [`aa3e6cd`](https://github.com/queria-io/fdl/commit/aa3e6cd2cf61787b215b11dc5a1b6a58e2d5853b))

- Keep fdl's local files in one folder and one config, and drop what no one writes
  ([#86](https://github.com/queria-io/fdl/pull/86),
  [`8cf07e7`](https://github.com/queria-io/fdl/commit/8cf07e7155605fe6959a69fdf28ddb81ef3d6558))

* refactor!: keep fdl's local files in one folder and one config, and drop what no one writes

- fdl clone keeps its state in <working>.fdl/ (state.json, data/, pending/), as .git/ sits in a Git
  working tree, instead of <working>.fdl.json, <working>.data/ and <working>.pending/ beside the
  working metadata. The name no longer reads as the dataset's fdl.json - fdl config writes the
  [author] table of ~/.config/fdl/config.toml, the file that already holds the credential helpers,
  instead of config.json. FDL_CONFIG names it for both - The specification drops
  metadata/<format>.db with metadata_formats, and version.json.sig with signers: no writer or reader
  implements them - data_dir may start with objects/: the folder held tree files, which tables.json
  replaced - The state no longer carries pending.objects, which was always empty

BREAKING CHANGE: a working metadata cloned by an earlier fdl must be cloned again, and author.name
  and author.email set with fdl config again.

* docs(cli): fdl config writes config.toml

* docs(cli): name the credential helper as the Japanese page does

* fix: keep config.toml's other keys in place, explain an earlier fdl's clone, and still expire
  metadata/

- fdl config rewrites [author] where it is, or appends it, so keys before the first table stay at
  the top level; it reads only a table named author - A working metadata cloned by an earlier fdl
  gets a message that says so - fdl expire still deletes versions/<ID>/metadata/, which earlier
  versions of the specification allowed

### Breaking Changes

- A working metadata cloned by an earlier fdl must be cloned again, and author.name and author.email
  set with fdl config again.

- Writers no longer write fdl. tags; they write _fdl.


## v0.34.0 (2026-11-22)

### Documentation

- **spec**: Declare keys and assets in tables.json, merge by cells, drop earlier formats
  ([#83](https://github.com/queria-io/fdl/pull/83),
  [`6cfb536`](https://github.com/queria-io/fdl/commit/6cfb5365b140340309d511ffcf2ee7dfdbb2c701))

### Features

- Declare keys, assets, profiles and dependencies in tables.json and merge by cells
  ([#84](https://github.com/queria-io/fdl/pull/84),
  [`0943f77`](https://github.com/queria-io/fdl/commit/0943f7756d63662177968709de3ec345dae0f9d9))


## v0.33.0 (2026-11-21)

### Bug Fixes

- Allow descriptions kept as table rows, and keep comments when merging
  ([#80](https://github.com/queria-io/fdl/pull/80),
  [`0675306`](https://github.com/queria-io/fdl/commit/0675306b4f74ee5e5197f0788728ada352721c1e))

- Profile a view again only when a table or view it reads changed
  ([#81](https://github.com/queria-io/fdl/pull/81),
  [`3a760ed`](https://github.com/queria-io/fdl/commit/3a760ed884b7206538fcbc994c12fa0ca8aead9c))

### Documentation

- **spec**: Keep primary keys, assets and catalogs as DuckLake tags and drop dataset.json and
  tree.json ([#77](https://github.com/queria-io/fdl/pull/77),
  [`945dab3`](https://github.com/queria-io/fdl/commit/945dab3a94ac579386c1572007972aa7be8fbef4))

* docs(spec)!: keep primary keys, assets and catalogs as DuckLake tags and drop dataset.json and
  tree.json

A version no longer carries dataset.json, tree.json or files under objects/. What FDL reads about a
  table or a view is kept in the metadata as tags: fdl.primary_key and fdl.assets on tables,
  fdl.catalogs on views. Titles, descriptions, licenses, sources and guides are left to the host.

Earlier versions keep their files: readers may ignore dataset.json and tree.json, read primary keys,
  assets and catalogs from dataset.json when a version has no tags, and files under objects/ stay
  shared objects until the versions that list them are taken out of retention.

* docs(spec): compare fdl. tags only, follow renamed columns, and keep checks for earlier versions

Tags are written after the parent's snapshot so a change to tags alone shows in diff. Renamed
  columns are followed by ID. An earlier version is one with dataset or tree, its dataset.json stops
  deletion when unreadable, and a push still needs the files its tree.json lists. diff.tags covers
  views. The stability page lists the fdl. tags.

### Features

- Skip the profile of a table or view tagged fdl.profile = false
  ([#82](https://github.com/queria-io/fdl/pull/82),
  [`31a743c`](https://github.com/queria-io/fdl/commit/31a743c803b2b5f88818972477c26ed62e7491c8))

- Write primary keys, assets and catalogs as fdl. tags in the metadata
  ([#78](https://github.com/queria-io/fdl/pull/78),
  [`eeab3e9`](https://github.com/queria-io/fdl/commit/eeab3e9e35546000428f98c769baeed1ac8ef9d5))

* docs(spec)!: keep primary keys, assets and catalogs as DuckLake tags and drop dataset.json and
  tree.json

A version no longer carries dataset.json, tree.json or files under objects/. What FDL reads about a
  table or a view is kept in the metadata as tags: fdl.primary_key and fdl.assets on tables,
  fdl.catalogs on views. Titles, descriptions, licenses, sources and guides are left to the host.

Earlier versions keep their files: readers may ignore dataset.json and tree.json, read primary keys,
  assets and catalogs from dataset.json when a version has no tags, and files under objects/ stay
  shared objects until the versions that list them are taken out of retention.

* docs(spec): compare fdl. tags only, follow renamed columns, and keep checks for earlier versions

Tags are written after the parent's snapshot so a change to tags alone shows in diff. Renamed
  columns are followed by ID. An earlier version is one with dataset or tree, its dataset.json stops
  deletion when unreadable, and a push still needs the files its tree.json lists. diff.tags covers
  views. The stability page lists the fdl. tags.

* feat: write primary keys, assets and catalogs as fdl. tags in the metadata

fdl commit writes fdl.primary_key and fdl.assets on tables and fdl.catalogs on views from
  dataset.json, still writing dataset.json as before. files.json carries each table's primary_key
  and assets, and diff lists the tables and views whose tags changed.

* fix: give a change of tags alone its own snapshot and check primary keys

Tags are written before the snapshot range is taken. When the last snapshot is the parent's and the
  tags differ, a new snapshot holds them; unchanged tags are not rewritten. dataset.json's
  primary_key must be a list of the table's columns, each once. A tag naming a missing table raises
  CatalogError. The fdl diff reference lists the tags key.


## v0.32.0 (2026-11-16)

### Features

- Keep only the last snapshot in a version's metadata and read earlier versions from their own
  metadata ([#76](https://github.com/queria-io/fdl/pull/76),
  [`9da0e4d`](https://github.com/queria-io/fdl/commit/9da0e4d6b97109a088754f856194b27be5fd3cd9))

- Keep tree files under objects/ and make tables/ the default data_dir
  ([#74](https://github.com/queria-io/fdl/pull/74),
  [`df01560`](https://github.com/queria-io/fdl/commit/df0156099e3270c89869b7aa3fcf4bbe24b4993a))

- Read only dataset.json and leave its meaning to the writer and host
  ([#73](https://github.com/queria-io/fdl/pull/73),
  [`48c15ce`](https://github.com/queria-io/fdl/commit/48c15ce56e22978a05d740f280e45253a527c666))

### Refactoring

- Stop renaming extensions in dataset.json and drop unused catalog helpers
  ([#75](https://github.com/queria-io/fdl/pull/75),
  [`c5a8525`](https://github.com/queria-io/fdl/commit/c5a852580edbdf36a3c1f4f531d7d7e92444fa73))


## v0.31.0 (2026-11-15)

### Documentation

- Keep withdrawn data out of expired.json by and message
  ([#72](https://github.com/queria-io/fdl/pull/72),
  [`e5147f9`](https://github.com/queria-io/fdl/commit/e5147f936f39356648a7b7e1afaaaafe56492b3b))

- Leave forks out of FDL and say by is free text ([#70](https://github.com/queria-io/fdl/pull/70),
  [`2432a0a`](https://github.com/queria-io/fdl/commit/2432a0a18528b12f46530b3aea2e0988bcd04521))

### Features

- Record why versions are taken out in expired.json message
  ([#71](https://github.com/queria-io/fdl/pull/71),
  [`d3616b7`](https://github.com/queria-io/fdl/commit/d3616b73a2a89ff8fbfac1dde51a424f5a5ac6f9))


## v0.30.0 (2026-11-15)

### Bug Fixes

- Reject an --objects file that names no objects and read each version once
  ([#69](https://github.com/queria-io/fdl/pull/69),
  [`14e91da`](https://github.com/queria-io/fdl/commit/14e91da3a022d7afdb113aa9edb3bc884386fc54))

### Features

- Keep merge bases with main and count retention on each branch
  ([#67](https://github.com/queria-io/fdl/pull/67),
  [`054228d`](https://github.com/queria-io/fdl/commit/054228dc43319c64e2b73998af656089d9297424))

* feat!: keep merge bases with main and count retention on each branch

fdl expire now decides for every live version at once, as the spec's new "Choosing the versions to
  take out" says: it keeps the versions refs point at, their merge bases with main, the newest
  --keep on each branch's first-parent line, and those made since --since or within --grace. Other
  versions, such as the parents a merge brought in other than its first and the heads of deleted
  request refs, are taken out. cases/retention.json holds the cases every implementation agrees on.

BREAKING CHANGE: fdl expire drops --ref and takes --grace (default 7d). repo.prune takes no newest
  version and takes grace.

* fix: read each version once when choosing what to expire, and fix the retention cases example

- Name the objects a withdrawal deleted in expired.json
  ([#68](https://github.com/queria-io/fdl/pull/68),
  [`584e515`](https://github.com/queria-io/fdl/commit/584e5153389030d8e7a3d6ead7d69738ff46ec8f))

* feat: name the objects a withdrawal deleted in expired.json

Withdrawal now records the deleted data files (from data_dir) and assets (by sha256) as `deleted` in
  each withdrawn version's expired.json. Mirrors delete exactly those, and hosts refuse to place
  them again, so an old copy cannot bring withdrawn data back. Running a withdrawal again keeps the
  names the first run wrote.

* feat: apply another repository's withdrawal by the objects it names

fdl withdraw --objects takes an expired.json (or its deleted) from the repository a mirror or fork
  was copied from: every live version that reaches a named object is withdrawn too, and named
  objects still there are deleted. --json prints the plan, listing refs that block it instead of
  failing, for a host that moves them first.

* fix: read the data files of an s3:// repository with the AWS_* keys

withdraw and gc open each version's metadata to find the assets its rows reach. Over S3 DuckDB had
  no secret for the data files, so they could not be read; the same secret fdl clone makes is now
  used.

- Take the author from fdl config or FDL_AUTHOR_NAME when --author is left out
  ([#66](https://github.com/queria-io/fdl/pull/66),
  [`37da487`](https://github.com/queria-io/fdl/commit/37da487e4a156263091d4f1022475d386d19694f))

* feat: take the author from fdl config or FDL_AUTHOR_NAME when --author is left out

fdl config author.name and author.email keep who makes the versions in ~/.config/fdl/config.json.
  FDL_AUTHOR_NAME and FDL_AUTHOR_EMAIL override them, and --author overrides both.

* fix: take the author's name and email from one place, and report a broken config.json


## v0.29.0 (2026-11-15)

### Features

- Record who takes a version out in expired.json, and keep version.json on withdrawal
  ([#65](https://github.com/queria-io/fdl/pull/65),
  [`1d3159b`](https://github.com/queria-io/fdl/commit/1d3159b4a50d309424b4b25a756477f7c225934b))

A withdrawal no longer deletes version.json: it rewrites the fields that hold the data, so every
  repository holds its history back to the first version. expire and withdraw take --by, recorded in
  expired.json.

- Write the version's dataset.json, README and docs/ on clone
  ([#64](https://github.com/queria-io/fdl/pull/64),
  [`1f37b04`](https://github.com/queria-io/fdl/commit/1f37b047866e662ff967e4adda561ed5ba5018e1))

A clone made only the working metadata, so whoever cloned a dataset had to write its description
  again before they could commit. Clone now writes the version's dataset.json (without what commit
  fills in) and the files of its tree.json into the current folder, unless a description is already
  there.


## v0.28.0 (2026-11-15)

### Bug Fixes

- Refuse a data_dir that is not a folder under the root, and a build checked out before data_dir
  moved ([#62](https://github.com/queria-io/fdl/pull/62),
  [`fba88fc`](https://github.com/queria-io/fdl/commit/fba88fcc54b4cb0ad7106edb4b99009d4f6a9f43))

- The spec states what data_dir may be (segments of [a-z0-9_.-], ending in /, not under versions/,
  refs/ or assets/), that it is used as written and never corrected, and cases/data-dir.json lists
  values every implementation runs - read_config refuses other values, so "data" no longer writes
  datamain/... while other readers read data/main/... - Layout describes how a host changes
  data_dir; Data files says files outside data_dir are reached by no version and are the host's to
  delete - checkout remembers data_dir, and commit and push refuse when fdl.json names another one,
  saying so, instead of failing on missing data files - Two collection cases: a former data_dir is
  left alone, and an invalid data_dir deletes nothing

BREAKING CHANGE: a repository whose data_dir breaks the rules is refused instead of read.

### Features

- Rename fdl checkout to fdl clone ([#63](https://github.com/queria-io/fdl/pull/63),
  [`e4213e8`](https://github.com/queria-io/fdl/commit/e4213e8b6c9499367004e2fba9deaf100b49d94a))

### Breaking Changes

- A repository whose data_dir breaks the rules is refused instead of read.


## v0.27.0 (2026-11-15)

### Features

- Name the frozen DuckLake metadata metadata.db and record it as metadata
  ([#61](https://github.com/queria-io/fdl/pull/61),
  [`babd57f`](https://github.com/queria-io/fdl/commit/babd57fe57a45468019f00042e9d52f011afe15d))

* feat!: name the frozen DuckLake metadata metadata.db and record it as metadata

A version's metadata file is now versions/<ID>/metadata.db, recorded under "metadata" in
  version.json; other DuckLake formats go under metadata/, and fdl.json declares them as
  metadata_formats. Readers open the name the record gives, so versions written by 0.26 and earlier
  (ducklake.duckdb, recorded as "catalog") are still read.

BREAKING CHANGE: version.json records the metadata file as "metadata", and fdl.json's
  catalog_formats is now metadata_formats.

* docs: redirect the old working catalog page

* fix(expire): also drop the other formats that fdl-cli 0.26 and earlier kept under catalogs/

### Breaking Changes

- Version.json records the metadata file as "metadata", and fdl.json's catalog_formats is now
  metadata_formats.


## v0.26.0 (2026-11-14)

### Features

- Profile views, and measure wide tables a hundred columns at a time
  ([#60](https://github.com/queria-io/fdl/pull/60),
  [`e6c3442`](https://github.com/queria-io/fdl/commit/e6c34429590eedfcee7b568f6c030b497c5ef668))

* feat!: profile tables with fdl profile instead of at commit

fdl commit no longer writes profiles. fdl profile <working> profiles the version committed there,
  for fdl push to upload with it; fdl profile <remote> adds the profiles a pushed version lacks. The
  spec lets a version get a missing profile later.

BREAKING CHANGE: fdl commit writes no profiles. Run fdl profile between fdl commit and fdl push to
  keep writing them.

* feat: profile tables at push instead of commit

fdl push profiles the version it uploads (--no-profile skips it), so the steps stay commit and push.
  fdl profile <remote> is left for versions pushed without profiles. Also warns of tables that could
  not be read, lists the version's profiles in one request, and updates the spec wording.

* fix: keep fdl push working when profiling cannot read the working catalog

Read dataset.json and the working catalog inside the guarded block, so a missing or unreadable
  catalog only warns. Profile again when a stopped push left some tables without profiles.

* feat: profile views, and measure wide tables a hundred columns at a time

A view's profile is measured from the rows its query returns, with the columns DESCRIBE gives. It
  keeps the parent's profile only while its sql is the parent's and no table's data files changed.

The column statistics now run in queries of at most 100 columns. One query over hundreds of
  count(DISTINCT) ran out of memory, as DuckDB holds a hash table for each at once.

* fix: re-profile a view when any view's query changed

A view may read another view, so a view keeps its parent's profile only when every view's sql and
  every table's data files are the parent's. Fetch the parent's dataset.json only when there are
  views, list more of DuckDB's temporal types, and describe view profiling in push --help.

### Breaking Changes

- Fdl commit writes no profiles. Run fdl profile between fdl commit and fdl push to keep writing
  them.


## v0.25.0 (2026-11-14)

### Bug Fixes

- Keep fdl push working when profiling cannot read the working catalog
  ([#59](https://github.com/queria-io/fdl/pull/59),
  [`59bb12c`](https://github.com/queria-io/fdl/commit/59bb12cfe2308a2c71d6471f8d5e1e40e8b48393))

* feat!: profile tables with fdl profile instead of at commit

fdl commit no longer writes profiles. fdl profile <working> profiles the version committed there,
  for fdl push to upload with it; fdl profile <remote> adds the profiles a pushed version lacks. The
  spec lets a version get a missing profile later.

BREAKING CHANGE: fdl commit writes no profiles. Run fdl profile between fdl commit and fdl push to
  keep writing them.

* feat: profile tables at push instead of commit

fdl push profiles the version it uploads (--no-profile skips it), so the steps stay commit and push.
  fdl profile <remote> is left for versions pushed without profiles. Also warns of tables that could
  not be read, lists the version's profiles in one request, and updates the spec wording.

* fix: keep fdl push working when profiling cannot read the working catalog

Read dataset.json and the working catalog inside the guarded block, so a missing or unreadable
  catalog only warns. Profile again when a stopped push left some tables without profiles.

### Features

- Profile tables at push instead of commit ([#58](https://github.com/queria-io/fdl/pull/58),
  [`95803d8`](https://github.com/queria-io/fdl/commit/95803d81860ba72a8887b1494a9a5b8bc4aff674))

* feat!: profile tables with fdl profile instead of at commit

fdl commit no longer writes profiles. fdl profile <working> profiles the version committed there,
  for fdl push to upload with it; fdl profile <remote> adds the profiles a pushed version lacks. The
  spec lets a version get a missing profile later.

BREAKING CHANGE: fdl commit writes no profiles. Run fdl profile between fdl commit and fdl push to
  keep writing them.

* feat: profile tables at push instead of commit

fdl push profiles the version it uploads (--no-profile skips it), so the steps stay commit and push.
  fdl profile <remote> is left for versions pushed without profiles. Also warns of tables that could
  not be read, lists the version's profiles in one request, and updates the spec wording.

- Profile tables with fdl profile instead of at commit
  ([#57](https://github.com/queria-io/fdl/pull/57),
  [`20f21ac`](https://github.com/queria-io/fdl/commit/20f21acca7ba6effc3af1f9c1c39522f982ce68f))

fdl commit no longer writes profiles. fdl profile <working> profiles the version committed there,
  for fdl push to upload with it; fdl profile <remote> adds the profiles a pushed version lacks. The
  spec lets a version get a missing profile later.

BREAKING CHANGE: fdl commit writes no profiles. Run fdl profile between fdl commit and fdl push to
  keep writing them.

### Breaking Changes

- Fdl commit writes no profiles. Run fdl profile between fdl commit and fdl push to keep writing
  them.


## v0.24.3 (2026-11-13)

### Bug Fixes

- Write the ref again when a push finds it already at the version
  ([#56](https://github.com/queria-io/fdl/pull/56),
  [`a11abaf`](https://github.com/queria-io/fdl/commit/a11abaf3643d914167ee4ef41421daa68b769955))

* fix: write the ref again when a push finds it already at the version

A host that does its own work when a ref moves may stop after moving it. Pushing again returned
  early because the ref already held the version, so the host never finished. The writer now writes
  the ref again, to the same version and on condition of the ETag it read.

* fix: write the ref again after a retried write and in forward

A ref write whose first attempt moved the ref, with its answer lost, may leave the host stopped
  after the move. forward returned early on the same version as push did. Both now write the ref
  again, and the test checks the write is conditional on the ETag read.


## v0.24.2 (2026-11-13)

### Bug Fixes

- Give requests over HTTP a timeout so a silent host fails instead of hanging
  ([#54](https://github.com/queria-io/fdl/pull/54),
  [`a7070a5`](https://github.com/queria-io/fdl/commit/a7070a5c06de0a6cd1e8862d9afa766fb822759f))

- Reuse a parent's profile when only files.json's columns key differs
  ([#55](https://github.com/queria-io/fdl/pull/55),
  [`30223cb`](https://github.com/queria-io/fdl/commit/30223cb158d86db0a5aad216dd06d0f9483c9637))

* fix: reuse a parent's profile when only files.json's columns key differs

A parent written before files.json listed each table's columns never matched, so every commit on top
  of it profiled every table from all of its data. Compare only the data files; profiles.reusable
  already checks the columns.

* fix: still compare the columns when the parent's files.json lists them

Comparing only the data files kept a stale profile for a column dropped and added again under the
  same name and type: the data files and the names and types match, but the column is new and has no
  values. Leave the columns out of the comparison only for a parent written before files.json listed
  them.


## v0.24.1 (2026-11-13)

### Bug Fixes

- A version reaches every data file its catalog names
  ([#52](https://github.com/queria-io/fdl/pull/52),
  [`88a2bbc`](https://github.com/queria-io/fdl/commit/88a2bbcfa40c71742642eaf61e394fadad781f98))

* fix: a version reaches every data file its catalog names

The spec says a version reaches a data file when its catalog names it, and fdl push checks every
  such file. gc counted only the files in files.json's tables, which are those at the version's
  snapshot, and so deleted files that older snapshots in a live catalog still name. The next push of
  that catalog was refused for missing files.

files.json gains named: every data and delete file the catalog names. gc keeps those, and opens the
  catalog for a files.json without named. The spec says so, and that a withdrawal's clean version
  must expire the snapshots that held the data.

* docs(spec): rules for deleting shared objects safely, and shared collection cases

Deleting is the one step that cannot be undone. Write down that a process deletes nothing it cannot
  account for, reads the versions again before deleting, deletes by key, and agrees with every other
  implementation on the cases in cases/collection.json.


## v0.24.0 (2026-11-13)

### Features

- List each table's columns in files.json ([#53](https://github.com/queria-io/fdl/pull/53),
  [`98ae9fd`](https://github.com/queria-io/fdl/commit/98ae9fde19ec660778dd653add508b77bd882b54))

Readers without DuckDB can map Parquet columns by field_id from the catalog's column IDs and types,
  without reading every file's footer.


## v0.23.0 (2026-11-11)

### Bug Fixes

- Re-ask the credential helper on 401, check IDs and paths, and specify merging
  ([#50](https://github.com/queria-io/fdl/pull/50),
  [`74b2d9b`](https://github.com/queria-io/fdl/commit/74b2d9b88dcf77f7ff6eb1c184919ccf62f51d88))

- Restore, pending commits, status and gc after review
  ([#49](https://github.com/queria-io/fdl/pull/49),
  [`73799be`](https://github.com/queria-io/fdl/commit/73799bedd7baedbd67054910b161e46cf5ea3883))

### Features

- Fdl merge and fdl branch ([#51](https://github.com/queria-io/fdl/pull/51),
  [`5e88708`](https://github.com/queria-io/fdl/commit/5e88708ade5ac84131a2a69dc285886c25af2fc6))

* feat: fdl merge and fdl branch

fdl merge merges another branch into the working catalog's branch, as the spec's Merging section
  describes: a table only one side changed comes over, rows of a table both changed are merged by
  the primary key both declare, and anything both changed differently is a conflict that makes no
  version. A merge whose base is ours checks out theirs, and push then moves the branch there. fdl
  branch lists, starts and deletes branches.

A push is now accepted when the version descends from what the branch holds, through every parent,
  and is_ancestor no longer stops at seq, which a merge does not raise past the version it merged.

* fix: merge review findings: revert by first parent, temp names, table aliases, warnings

- Fdl revert, fdl push separate from fdl commit, and fdl gc
  ([#48](https://github.com/queria-io/fdl/pull/48),
  [`6e3ade9`](https://github.com/queria-io/fdl/commit/6e3ade956131cc9a5cd70fe1da6ebffb0aaa3bb7))


## v0.22.0 (2026-11-10)

### Features

- Checkout --storage writes new data files to the repository's storage; keep unknown dataset.json
  keys ([#47](https://github.com/queria-io/fdl/pull/47),
  [`3df2120`](https://github.com/queria-io/fdl/commit/3df212081c9cf79ebfab2582981171462a88fa96))

- Diff, show and status; DuckDB 2.0; keep the token on its origin; check catalogs on checkout; docs
  for a beta ([#44](https://github.com/queria-io/fdl/pull/44),
  [`13b83d5`](https://github.com/queria-io/fdl/commit/13b83d59f0ad936895e312b46fecf755c24b6138))

- Record what changed since the parent in version.json
  ([#46](https://github.com/queria-io/fdl/pull/46),
  [`eee1ec3`](https://github.com/queria-io/fdl/commit/eee1ec3099bceea5938c68c4d656182512ea4718))

- **dataset**: Read depends_on from a table's SQL ([#45](https://github.com/queria-io/fdl/pull/45),
  [`75003ba`](https://github.com/queria-io/fdl/commit/75003ba5d97efed5868b0297a9e28953b69b13f7))


## v0.21.1 (2026-11-08)

### Bug Fixes

- Retry a data file upload when storage answers 5xx or 429
  ([#43](https://github.com/queria-io/fdl/pull/43),
  [`2fcaaf5`](https://github.com/queria-io/fdl/commit/2fcaaf56953237a4c7ae6c042d1b607e09752749))


## v0.21.0 (2026-11-06)

### Bug Fixes

- **withdraw**: Delete the assets only withdrawn versions reach
  ([#41](https://github.com/queria-io/fdl/pull/41),
  [`33a452e`](https://github.com/queria-io/fdl/commit/33a452e2de9ab0640a32a6550fd21851ba4dc038))

A version reaches the assets its tree.json lists and those its asset columns hold. Withdrawal now
  deletes those no kept version reaches, before the data files, so a run that stops half way can
  still work them out.

### Features

- **profiles**: List every value of a column with up to 2,000 distinct values
  ([#42](https://github.com/queria-io/fdl/pull/42),
  [`50a9333`](https://github.com/queria-io/fdl/commit/50a9333fc7b1d2fae990d555ed1393d11d01328c))


## v0.20.1 (2026-11-06)

### Bug Fixes

- Withdraw a version already past retention by deleting unread files at once
  ([#40](https://github.com/queria-io/fdl/pull/40),
  [`d9e3788`](https://github.com/queria-io/fdl/commit/d9e3788b6ffb429a9d301491a5e2a73eca8d891f))


## v0.20.0 (2026-11-06)

### Documentation

- Drop the note that the draft spec changes as tools are built
  ([#36](https://github.com/queria-io/fdl/pull/36),
  [`de531b8`](https://github.com/queria-io/fdl/commit/de531b806a3b1d65fe4e5347ce203d22573981d6))

### Features

- Write a profile of each table beside a version ([#39](https://github.com/queria-io/fdl/pull/39),
  [`bdabd3f`](https://github.com/queria-io/fdl/commit/bdabd3fcd3f0b777609de78691b8ad64a1c40c26))


## v0.19.0 (2026-11-06)

### Features

- Keep the files rows point at and a version's other files as assets, listed in tree.json
  ([#38](https://github.com/queria-io/fdl/pull/38),
  [`8c49933`](https://github.com/queria-io/fdl/commit/8c49933158f31f8c40d267ee76a6ed8e331b548b))

A column marked asset holds the sha256 of a file stored at assets/<sha256>. A version's other files
  (README.md and docs/) go in versions/<ID>/tree.json, path to sha256, as Git's tree does; they are
  stored as written and links are resolved through the tree. fdl commit uploads both, --assets gives
  the folder of the files rows point at, and fdl assets lists a folder as CSV.

Co-authored-by: Claude <noreply@anthropic.com>


## v0.18.2 (2026-11-03)

### Bug Fixes

- Refuse a version past retention in fdl url, and explain how FDL works
  ([#35](https://github.com/queria-io/fdl/pull/35),
  [`1130813`](https://github.com/queria-io/fdl/commit/1130813857d6dd5596c3b7fbb6ef3717b94c16f6))


## v0.18.1 (2026-11-03)

### Bug Fixes

- Compare a rebuild over HTTP with the new files where they were written
  ([`c0f091a`](https://github.com/queria-io/fdl/commit/c0f091a76831b58afa91be16643e3b08ae9ae2c1))

A working catalog of a repository over HTTP writes new data files to a local folder, but comparing
  with the parent read them under the repository's URL. The read failed (404), the commit fell back
  to making a version, and every rebuild made one even when nothing changed.


## v0.18.0 (2026-11-03)

### Bug Fixes

- Send the file's Content-Type to signed URLs, ask again for expiring ones, plan withdrawals from
  files.json
  ([`be180a3`](https://github.com/queria-io/fdl/commit/be180a3e23364cd28ec975bac7bcc59c2ae7b6bd))

### Features

- Fdl withdraw
  ([`2f3faf3`](https://github.com/queria-io/fdl/commit/2f3faf3cf21587f38e6322604cb0c7c83640d564))

Withdraw versions that hold data that must not be published: delete the tags that point at them, the
  data files no kept version reads, then their catalogs, and mark them withdrawn. Without --yes it
  only prints the plan. The spec now deletes data files before catalogs, so a stopped run can be run
  again.

- Refs.json and fdl tag
  ([`200a613`](https://github.com/queria-io/fdl/commit/200a6137e4451af6d5789d9a741fb54863dc7486))

Rewrite refs.json after a push or a tag moves a ref, as the spec asks. A host that keeps refs.json
  itself may refuse the write with 403. Add fdl tag to list, create and delete tags, which never
  move.

- Upload straight to storage through a batch of signed URLs
  ([`a2b59cd`](https://github.com/queria-io/fdl/commit/a2b59cdfc2d1dd5c1f52dc013b4d8553624aeadd))

Add POST ?batch to the HTTP protocol, after Git LFS's batch API: a host hands out upload URLs for
  files written once, and the writer sends them straight to storage. A host without batches, or a
  file it will not sign for (413), goes through the host as before.


## v0.17.0 (2026-11-03)

### Bug Fixes

- Compare rows by value and check the description first
  ([`5d17ae5`](https://github.com/queria-io/fdl/commit/5d17ae57ee79af2cf02ffe7ffd12f72176ecbdc0))

hash() gives NULL and empty nested values the same hash, so rows are compared with EXCEPT ALL once
  the counts match. The dataset.json check runs before reading rows, table names are escaped, and
  the message no longer names the checked-out version as where the branch is.

- Count a table's rows as a reader would
  ([`ca8c020`](https://github.com/queria-io/fdl/commit/ca8c02095f11763adbfb72c556fe00da1c0488a9))

dataset.json took rows from ducklake_table_stats, which keeps counting rows that were deleted or
  updated. Rows are now the live data files' records less what their delete files remove.

### Documentation

- Add a guide to reading without DuckDB
  ([`b61328e`](https://github.com/queria-io/fdl/commit/b61328ef8ac0585dd5d547f25c8e0511370d4f28))

### Features

- Credential helper in fdl's config, views in dataset.json, and annotations
  ([#30](https://github.com/queria-io/fdl/pull/30),
  [`e082f2b`](https://github.com/queria-io/fdl/commit/e082f2b189bae5491da0863bd1c48b1519e920f0))

BREAKING CHANGE: tokens saved by `fdl login` are no longer read. Set `FDL_TOKEN` or a credential
  helper in fdl's config. `dataset.json` and `version.json` write `annotations` instead of
  `extensions`.

- Make no version when nothing changed
  ([`fc08213`](https://github.com/queria-io/fdl/commit/fc08213f60195a474238f22bb1a513d903f8182e))

fdl commit compares the working catalog's last snapshot with the parent's. No new snapshot, or the
  same tables, views, columns and rows (as a multiset) and the same dataset.json, prints "Nothing to
  commit" and leaves the branch. Files are compared first, so rows are read only for tables written
  to new files. --allow-empty makes the version anyway; rows that cannot be read are taken as
  changed.

### Breaking Changes

- Tokens saved by `fdl login` are no longer read. Set `FDL_TOKEN` or a credential helper in fdl's
  config. `dataset.json` and `version.json` write `annotations` instead of `extensions`.


## v0.16.0 (2026-11-01)

### Documentation

- Compare files.json with Git's reachability bitmap
  ([`181a738`](https://github.com/queria-io/fdl/commit/181a738c9b09dde2e74adea19b9b520884d76833))

### Features

- Index each table's files in files.json, not version.json
  ([`74412af`](https://github.com/queria-io/fdl/commit/74412af89913284ea48ab66f333da0725fb724b9))

files.json sits beside the catalog as an optional index made from it, like Git's commit-graph.
  version.json names it with its size and sha256. Tables with a renamed column are marked, and
  readers without DuckLake must not read a table with deletes or renamed columns. Expiry deletes the
  index with the catalogs.

- List each table's files in version.json
  ([`1134b2d`](https://github.com/queria-io/fdl/commit/1134b2df324b6eb3fe0fa3598c5bf355bed64561))

Readers without DuckDB (a Worker reading Parquet by range) need to know which files make up a table
  at a version. commit now writes tables with each data file's path under data_dir, rows, bytes,
  footer size and its delete file.


## v0.15.0 (2026-11-01)

### Features

- Read tables from *.table.yml files beside the description
  ([`3ffa77a`](https://github.com/queria-io/fdl/commit/3ffa77a620ec818ce59ea5f957c7b341bae72f8d))

A table can be described in its own file next to what builds it. fdl commit adds the tables in
  *.table.yml / *.table.json below the description's folder, skipping hidden folders.


## v0.14.1 (2026-11-01)

### Bug Fixes

- Name fdl in the User-Agent of HTTP requests
  ([`f1fa818`](https://github.com/queria-io/fdl/commit/f1fa818c02ff66ef50a6277d258719dc446bb129))

Cloudflare's browser integrity check refuses the default Python-urllib agent with 403 (error code
  1010), so checkout from such a host failed.


## v0.14.0 (2026-11-01)

### Documentation

- Add a Japanese translation of every page
  ([`0d7bb97`](https://github.com/queria-io/fdl/commit/0d7bb9707d51b83fe029fef8f875a4007f4669ee))

English stays the source. The Japanese pages live under docs/ja/ and are served at /ja/.

- Bring in dataset.json and pushing over HTTP from the implementation
  ([`0e7817b`](https://github.com/queria-io/fdl/commit/0e7817b9c120b7f683dcf00f23663480793e91f7))

Port the specification and CLI text of fdl#23 into the new pages: dataset.json in each version, the
  HTTP push requests, fdl login and commit --dataset.

- Fix review findings in the spec and guides
  ([`53e8cc4`](https://github.com/queria-io/fdl/commit/53e8cc4d20d4cfdc8dced8e529d899432aa1687f))

Name the HTTP repository as the exception to where new data files go, say a host answers HEAD
  requests, list withdrawal among the changes a version allows, add dataset.json to the second
  commit example, pass DATA_PATH in the README reader, and say versions have one parent.

- Rewrite the documentation with Blume and split the specification into pages
  ([`8bfdb79`](https://github.com/queria-io/fdl/commit/8bfdb79039a63ee82f260d4e5b5689b701d47e48))

Guide pages (getting started, concepts, how it works, guides) explain the format the way Git's
  documentation does; docs/spec/ is the normative specification, with the data_path and DuckLake
  format rules written in. GitHub Pages now builds the site with Blume.

- **spec**: Settle the open questions
  ([`b98a88f`](https://github.com/queria-io/fdl/commit/b98a88f4928a54deaa1c8298cd671c91d6b636a8))

Add refs.json, ASCII-only ref names, one parent per version in 0.1, optional SSH signatures
  (version.json.sig and signers in fdl.json), withdrawal, and leave retention defaults to hosts.
  Remove the open questions page.

### Features

- Describe every version in dataset.json
  ([`4608dec`](https://github.com/queria-io/fdl/commit/4608dec8631d12fafac2169ba5948f79988b202d))

dataset.json is now part of a version, listed in version.json with its hash. fdl commit reads it,
  refuses tables, columns and keys the format does not know, and fills in types, nulls, row counts
  and comments from the catalog. --attach is gone.

- Push to a repository over HTTP
  ([`659399b`](https://github.com/queria-io/fdl/commit/659399b12f06e50aa229b8dee9d42d725f6aa427))

A host can take pushes over plain HTTP: GET, HEAD and conditional PUT, a listing, and uploads in
  parts for large files. The writer needs a token (fdl login, or FDL_TOKEN) instead of keys to the
  storage.

DuckDB cannot write data files over HTTP, so a working catalog of such a repository writes new files
  to a folder beside it and reads the published ones where they are; commit makes both relative
  again and push uploads the new ones. commit --attach keeps a file beside the version.

- Read the description from dataset.yml too
  ([`c04b6e8`](https://github.com/queria-io/fdl/commit/c04b6e891428b82749b231ab69d77f783d3b69ea))

fdl commit looks for dataset.json, then dataset.yml, in the current directory. Licenses may be
  written as bare SPDX identifiers.


## v0.13.0 (2026-11-01)

### Features

- Give each repository an id in fdl.json
  ([`389ec96`](https://github.com/queria-io/fdl/commit/389ec96899d7c33fe0fbcf11d6d958de8b1fcb1a))

init writes a UUID that never changes, so a copy of a repository can tell it holds the same one.
  Repositories started without one still read.


## v0.12.1 (2026-10-30)

### Bug Fixes

- Publish as fdl-cli on PyPI
  ([`37afe71`](https://github.com/queria-io/fdl/commit/37afe717b53151f59f4c221292192bb0fba13995))

PyPI refuses the name fdl as too similar to an existing project. The command and the import name
  stay fdl.


## v0.12.0 (2026-10-30)

### Build System

- Publish as fdl on PyPI
  ([`c5fc6c1`](https://github.com/queria-io/fdl/commit/c5fc6c1b5141c000550a15a081d9a8dd71628138))

BREAKING CHANGE: the package is now fdl. frozen-ducklake stays at 0.11, the earlier tool.

### Continuous Integration

- Decouple PyPI publish into a retriable workflow
  ([`270f436`](https://github.com/queria-io/fdl/commit/270f436b63dd8d2f645682415ac968f9d7d9a0c2))

The publish step lived inside release.yml behind a released==true guard, so a failed upload could
  not be retried: re-running release.yml makes semantic-release refuse (the tag already exists) and
  the publish step is skipped. A trusted-publisher misconfiguration left v0.11.0 tagged and released
  on GitHub but never uploaded to PyPI, with no way to recover short of hand-publishing.

Move build+publish into publish.yml (workflow_dispatch, ref input) and have release.yml dispatch it
  with the new tag, mirroring the existing docs trigger. A stranded release can now be published
  with: gh workflow run publish.yml -R <owner>/fdl -f ref=<tag>

### Documentation

- Point to the legacy tag for the earlier tool
  ([`6a6773b`](https://github.com/queria-io/fdl/commit/6a6773b74b7c0a67f7bb1846169313099e809d29))

- Replace derivable project structure with a DuckLake gotcha
  ([`0f5228b`](https://github.com/queria-io/fdl/commit/0f5228b957be12a9636e90b158b9d3140f068120))

The project structure section only restated what `ls src/fdl/` shows. Replace it with the
  CALL-vs-SELECT trap in DuckLake maintenance functions, which is not apparent from any single file
  and corrupts the catalog when missed.

- The earlier tool lives on the legacy branch
  ([`33c0e8c`](https://github.com/queria-io/fdl/commit/33c0e8cc1366c78294c279f3aac5d21790e173a0))

### Features

- Replace the tool with the FDL repository format
  ([`eb4fbe7`](https://github.com/queria-io/fdl/commit/eb4fbe7297870d20c2969bc4cce1d2aa883475a1))

fdl now keeps versions of a DuckLake catalog the way Git keeps commits: versions/<ID>/ holds a
  frozen catalog and version.json (parents, author, message, sha256), refs/heads/main says which
  version readers get, and refs only move by conditional writes. Data files are shared between
  versions and never rewritten.

- docs/spec.md: the format - fdl.repo: init, checkout, commit, push, log, expire, prune -
  fdl.stores: a folder and S3 (conditional writes through boto3) - fdl command: init, checkout,
  commit, log, url, expire

BREAKING CHANGE: the earlier commands (pull, push by target, run, serve, sql and the rest) and their
  configuration are gone. The previous tool is kept at the v0.11.0 tag.

- Run on Python 3.10 and make boto3 an extra
  ([`675f6ac`](https://github.com/queria-io/fdl/commit/675f6ace4832e96de1678748aa0ac2fc32430ca5))

Tools that build on fdl as a library often support older Pythons and bring their own store, so the
  floor goes to 3.10 and S3 support moves to frozen-ducklake[s3].

### Breaking Changes

- The package is now fdl. frozen-ducklake stays at 0.11, the earlier tool.


## v0.11.0 (2026-07-11)

### Chores

- Update org references from flo8s to queria-io
  ([`5db19f5`](https://github.com/queria-io/fdl/commit/5db19f5c753582a06d125df2fe422967241059f2))

### Features

- Always run file cleanup on explicit fdl expire
  ([`302ca9d`](https://github.com/queria-io/fdl/commit/302ca9dd233b6b0fd4bfda0f1d9814ae5a20a32b))

Automatic expiration skips the file cleanup when no snapshot was expired, to avoid paying a
  DATA_PATH LIST (a network round-trip on S3) on every catalog write. That gate also applied to
  explicit fdl expire / fdl.expire() calls, leaving no way to remove orphaned files from a catalog
  whose snapshots are all within the retention window.

Explicit invocations now pass always_cleanup: leftovers from crashed writes are deleted even when
  nothing was expired, and --dry-run reports the file counts (a lower bound: files the expiration
  itself would schedule are only known once it runs). This supersedes the planned standalone prune
  command — DuckLake's ducklake_delete_orphaned_files knows which files are referenced by any
  snapshot, which a hand-rolled catalog-vs-storage diff would misjudge for time-travel data.

Also replace the stale prune.py entry in CONTRIBUTING.md with maintenance.py.

Closes #11

- Expire old snapshots and clean up data files on push
  ([`c018827`](https://github.com/queria-io/fdl/commit/c018827c4a41efbf96d2229cd96217643ff0af65))

Datasets that rebuild frequently accumulate snapshots and dead table versions (including their
  ducklake_inlined_data_* tables) forever, growing the catalog linearly with build count and slowing
  down the SQLite <-> DuckDB conversion in push/pull.

Before converting the catalog, push now expires snapshots older than
  maintenance.snapshot_retention_days (default: 7 days) via ducklake_expire_snapshots and, when
  anything was expired, deletes the data files those snapshots referenced
  (ducklake_cleanup_old_files) and orphaned files older than the cutoff
  (ducklake_delete_orphaned_files). Set maintenance.snapshot_retention_days = false to disable.

- Generalize expiration into fdl expire and auto-runs on writes
  ([`7779898`](https://github.com/queria-io/fdl/commit/777989882fee78643e714cac0972df0494a6499e))

Snapshot expiration hooked only into push left catalogs that are never pushed (local-only usage)
  growing forever. Promote it to a first-class maintenance capability:

- fdl expire TARGET [--retention-days N] [--dry-run] (CLI) and fdl.expire() (Python API) as the
  explicit primitive. - Automatic runs, comparable to git gc --auto: after fdl run / fdl sql when
  the command actually wrote to the catalog (detected by bracketing the latest snapshot id, so
  read-only commands stay side-effect free), and before the catalog conversion in fdl push. -
  maintenance.snapshot_retention_days = false now disables only the automatic runs; explicit fdl
  expire works regardless.

DuckLake's CHECKPOINT-driven maintenance (expire_older_than / delete_older_than options) was
  rejected: the options merely set defaults for the maintenance functions, and a checkpoint also
  flushes inlined data to parquet, defeating fdl's inlined small-table distribution.


## v0.10.3 (2026-06-10)

### Bug Fixes

- Support Typer 0.26+ in the root callback
  ([`546c9b7`](https://github.com/queria-io/fdl/commit/546c9b7f37c1431cee70132071cde5f34e1a82b2))

Typer 0.26 invokes the root callback outside an active click context when a subcommand is
  dispatched, so click.get_current_context() raised 'There is no active click context.' and broke
  every subcommand. Use the Typer-injected ctx parameter instead, and bump the dev lock to typer
  0.26.7.


## v0.10.2 (2026-06-09)

### Bug Fixes

- Support DuckDB 1.5.2 (DuckLake v1.0) SQLite catalogs
  ([`7613d59`](https://github.com/queria-io/fdl/commit/7613d593e33687153e3971dfe31fe9d75707159f))

duckdb 制約を >=1.5.2,<1.6 に更新。

build_attach_sql の SQLite 分岐で META_TYPE 'sqlite' を明示する。DuckDB 1.5 の DuckLake 拡張は bare
  'ducklake:<file>' の自動判定時に SQLite ATTACH へ storage_version を渡して 'Unsupported parameter for SQLite
  Attach: storage_version' で失敗するため。

_convert_ducklake_catalog では inline データを flush せず、ducklake_inlined_data_* テーブルを CTAS でそのままコピーして
  inline 行をカタログ内に保持する。push は DATA_PATH を公開先に書き換えるため、flush で parquet 化すると誤った場所に書かれ pull 時に欠落するのを防ぐ。

concurrency テストの attacher も SQLite では META_TYPE 'sqlite' + WAL を明示する。

### Chores

- Sync uv.lock with version 0.10.1
  ([`36f5cf5`](https://github.com/queria-io/fdl/commit/36f5cf57ebb69df94222288945d7f07dcab79724))


## v0.10.1 (2026-04-22)

### Bug Fixes

- Require SQLite local catalog; ignore legacy ducklake.duckdb
  ([`9b88ccd`](https://github.com/queria-io/fdl/commit/9b88ccd79fd413b01e5cf50795ebb8895024aceb))

catalog_path / catalog_url no longer fall back to ducklake.duckdb. pull_if_needed and do_push key
  off ducklake.sqlite only, so a legacy v0.8 workspace surfaces the standard "Run 'fdl init' or 'fdl
  pull <target>' first." error and FDL_CATALOG_URL never leaks duckdb:/// to downstream pipelines.

To migrate a legacy local catalog, run 'fdl pull <target> --force' once the remote has a catalog to
  pull from. The existing DuckDB->SQLite conversion in _convert_downloaded_catalog handles the
  rewrite.

- **dbt**: Use FDL_CATALOG_PATH in profiles.yml attach path
  ([`829a833`](https://github.com/queria-io/fdl/commit/829a833c6f9281ab7f391ecfedfbbc172ac497b9))

The DuckLake extension's ATTACH expects 'ducklake:<bare-path>', not 'ducklake:<sqlalchemy-url>'.
  Wrapping FDL_CATALOG_URL (sqlite:///...) in ducklake: produced 'ducklake:sqlite:///path' and
  dbt-duckdb treated that as a filename, raising "No such file or directory" for 'sqlite:////path'.

Use FDL_CATALOG_PATH (the bare absolute path) instead, matching how fdl sql builds its own ATTACH
  statements in build_attach_sql. FDL_CATALOG_URL remains the right variable for SQLAlchemy-style
  clients like dlt.

### Chores

- Sync uv.lock with current package version
  ([`f2db44b`](https://github.com/queria-io/fdl/commit/f2db44bf292fd8c91855990abcb2e7e24cc0306b))

### Continuous Integration

- Trigger docs rebuild after successful release
  ([`1e09465`](https://github.com/queria-io/fdl/commit/1e09465f8b7f633b6f16666c6efe6817bb3773f4))

The semantic-release step pushes the CHANGELOG.md update using GITHUB_TOKEN, so the downstream
  docs.yml workflow (which watches CHANGELOG.md) never fires. Kick docs.yml via workflow_dispatch at
  the end of release.yml; workflow_dispatch is exempt from the GITHUB_TOKEN recursion guard.


## v0.10.0 (2026-04-22)

### Chores

- Sync uv.lock with current package version
  ([`0534f4b`](https://github.com/queria-io/fdl/commit/0534f4b004ba32e105ae5b9d83070218a5856c1b))

### Features

- Redesign FDL_* environment variables around URLs and components
  ([`40ef01b`](https://github.com/queria-io/fdl/commit/40ef01b1faf8aaf1ecbde92d20002e90328f0bf1))

Replace path-oriented env vars with a URL-first, component-rich layout so pipeline code can pass
  values straight into DuckLake / dlt / dbt without scheme inference or urlparse.

Always-present keys: FDL_CATALOG_URL sqlite:///<abs>/ducklake.sqlite FDL_CATALOG_PATH absolute path
  to the catalog file FDL_DATA_URL s3://... (S3) or absolute path (local)

S3-only keys: FDL_DATA_BUCKET parsed from target URL FDL_DATA_PREFIX ends with
  ducklake.duckdb.files/ FDL_S3_* (unchanged)

BREAKING CHANGE: FDL_STORAGE, FDL_DATA_PATH, and FDL_CATALOG are removed. Use FDL_CATALOG_URL /
  FDL_CATALOG_PATH / FDL_DATA_URL instead.

### Breaking Changes

- Fdl_storage, FDL_DATA_PATH, and FDL_CATALOG are removed. Use FDL_CATALOG_URL / FDL_CATALOG_PATH /
  FDL_DATA_URL instead.


## v0.9.2 (2026-04-22)

### Bug Fixes

- Enable SQLite WAL mode and busy timeout on catalog attach
  ([`91e036a`](https://github.com/queria-io/fdl/commit/91e036a6e7b6e1aa7888ddc774663785fb681a4b))

Pass META_JOURNAL_MODE 'WAL' and BUSY_TIMEOUT 5000 as DuckLake ATTACH options for every SQLite
  catalog. META_JOURNAL_MODE is honored both on catalog creation and on re-attach, so v0.9 catalogs
  still in the default delete journal mode auto-migrate to WAL on the next FDL command. BUSY_TIMEOUT
  is per-connection and waits out the short lock windows that occur during concurrent writes,
  avoiding SQLITE_BUSY surfaces.

This finishes the v0.9 "local catalog is SQLite" switch: reads (fdl serve) and writes (fdl sql) no
  longer block each other, which was the original motivation for moving off DuckDB's exclusive file
  lock.

### Chores

- Sync uv.lock with current package version
  ([`5b4de27`](https://github.com/queria-io/fdl/commit/5b4de27a1a27b81813d95cd1fb2b8be813670eab))

### Documentation

- **dagster**: Rewrite integration guide around FDLResource and pool-based serialization
  ([`c8bf3d7`](https://github.com/queria-io/fdl/commit/c8bf3d7e416ba54c6d574a526e72712f7ec759f4))

Replace the pass-through ConfigurableResource example with an FDLResource exposing pull(), push(),
  and a get_connection() context manager that auto-pulls on entry and auto-pushes on successful
  exit. Assets now only describe the catalog transformation. Add a short section pointing S3-target
  users at Dagster concurrency pools (default_limit: 1) to avoid ETag races on parallel pushes. Drop
  the subprocess-style fdl.run example since Dagster prefers direct Python calls.

### Testing

- Pin regression guards for the pull review fixes
  ([`b8ceb9a`](https://github.com/queria-io/fdl/commit/b8ceb9a6014cb0436086b1e80ca9c0f69bf67964))

- test_pull_preserves_etag_when_conversion_fails: monkeypatches convert_duckdb_to_sqlite to raise,
  then verifies meta.json still holds the pre-pull ETag so the next pull retries instead of falsely
  reporting "Already up to date". - test_run_errors_when_target_has_no_catalog: additionally asserts
  that the misleading "pulled from <target>" log line does not appear above the catalog-missing
  error when the remote is empty.

- Pin WAL mode regression guards for SQLite catalogs
  ([`9ebe304`](https://github.com/queria-io/fdl/commit/9ebe3047083f6d799639da4be6edd27900671b63))

Assert journal_mode=wal on: - freshly created catalog from fdl init - sqlite catalog produced by the
  DuckDB -> SQLite conversion path - legacy v0.9 catalog forced back to delete mode, after any FDL
  command attaches it

Also assert that build_attach_sql() emits META_JOURNAL_MODE and BUSY_TIMEOUT for SQLite catalogs.


## v0.9.1 (2026-04-22)

### Bug Fixes

- Defer pull ETag update until catalog conversion succeeds
  ([`8d6b950`](https://github.com/queria-io/fdl/commit/8d6b950a2ac4842b757dfeec6ed9bb0443f4cc9e))

Three review findings addressed together:

1. fetch_from_s3 previously wrote the new remote ETag before _convert_downloaded_catalog ran. If the
  conversion failed (corrupt catalog, disk full, SIGKILL after unlink), the user was left with no
  local ducklake.sqlite but an updated meta.json, and the next fdl pull would report "Already up to
  date" while the project was silently back on a DuckDB local catalog. Write the ETag only after the
  conversion succeeds so failures retry on next pull.

2. pull_if_needed always returned a truthy reason string after do_pull, even when the remote was
  empty and no catalog was materialized. The caller (fdl run) then printed "No local catalog, pulled
  from TARGET" immediately before the red "No catalog" error from the catalog-missing guard. Return
  None when no catalog landed locally.

3. Add ``.tmp-shm`` to the leftovers list in _convert_ducklake_catalog. SQLite WAL mode creates -wal
  and -shm together; listing -wal without -shm was inconsistent with the stated intent of the
  cleanup block.


## v0.9.0 (2026-04-22)

### Documentation

- Drop legacy duckdb backward-compat notes from cli/working-with-data
  ([`fa32bd3`](https://github.com/queria-io/fdl/commit/fa32bd3efaaef51c5b0637f11fccce9dc48ef68d))

- Update guides for v0.9 SQLite-only local catalog
  ([`5daf2e5`](https://github.com/queria-io/fdl/commit/5daf2e5c8a641cfdd9b265490af6970f88fd9e8d))

- configuration.md: drop the ``catalog`` key row and fdl.toml example - reference/cli.md: drop
  --sqlite from fdl init; describe SQLite-first local layout and push/pull format conversion +
  data_path rewrite - integrations/dlt.md: SQLite is now the default, so dlt users no longer need
  --sqlite; simplify the setup steps - getting-started/quickstart.md: ducklake.duckdb ->
  ducklake.sqlite, and point to the new push-time data_path rewrite instead of the removed
  known-issue section

### Features

- Convert pulled catalog to local SQLite format
  ([`402d0d7`](https://github.com/queria-io/fdl/commit/402d0d7d95a0a2131d60a383ad4f159b7d85532a))

After downloading the remote DuckDB catalog, transparently convert it to ``ducklake.sqlite`` so the
  local workspace is always in the format that supports concurrent read/write. The
  ``ducklake.duckdb`` copy is removed once the conversion succeeds.

pull_from_local now takes ``target_name`` and ``project_dir`` so the conversion helper can locate
  the target directory consistently with fetch_from_s3.

- Require existing catalog before fdl push
  ([`fc7fe92`](https://github.com/queria-io/fdl/commit/fc7fe92d6e803577bfdd3cca78e55ac4938bdb65))

Match the policy already applied to ``fdl run`` / ``fdl sql`` / ``fdl duckdb``: refuse to operate
  when the target has no local catalog, and point the user at ``fdl init`` or ``fdl pull TARGET``.

Previously push would silently succeed-with-empty-payload: the SQLite -> DuckDB conversion was a
  no-op, ``_rewrite_catalog_data_path`` then opened a fresh zero-byte DuckDB file via
  duckdb.connect() and its UPDATE failed with a raw IOException, leaving a stray file behind.

BREAKING CHANGE: ``fdl push`` on an uninitialized target now exits 1 with a helpful error instead of
  succeeding with an empty upload.

- Require explicit init/pull before fdl run and fdl sql
  ([`b8c9851`](https://github.com/queria-io/fdl/commit/b8c98515efb6dc3a2d499d7b0394109967dbefa9))

Previously ``fdl run`` silently materialized an empty SQLite catalog when a target had neither local
  nor remote state, hiding typos in the target name and obscuring the distinction between "data
  lost" and "data never existed". ``fdl sql`` and ``fdl duckdb`` in the same state would surface the
  raw FileNotFoundError traceback from DuckLake.

Drop the auto-init branch from ``run_command`` and raise FileNotFoundError with a message pointing
  at ``fdl init`` or ``fdl pull TARGET``. Have the CLI wrappers (run / sync / sql / duckdb)
  translate that into a one-line red error and exit 1. Python API callers see the FileNotFoundError
  directly.

BREAKING CHANGE: ``fdl run`` no longer creates a catalog as a side effect. Users relying on the
  implicit init must now call ``fdl init`` or ``fdl pull`` before their first run/sync.

- Rewrite data_path on push from public_url
  ([`f9b8d25`](https://github.com/queria-io/fdl/commit/f9b8d25781784b8f67a2a51caff6caebe7f4f588))

Changing ``public_url`` in fdl.toml used to leave ``ducklake_metadata.data_path`` inside the catalog
  pointing at the old URL; deployments would then serve data files from the wrong origin unless
  users ran a manual UPDATE on the catalog. Push now rewrites the DuckDB copy's ``data_path`` to
  ``public_url/<datasource>/<ducklake.duckdb>.files/`` immediately after the SQLite->DuckDB
  conversion, so every upload is self-consistent with the current config.

Done on the DuckDB copy only: the local SQLite catalog is untouched, so a mid-push crash leaves
  local state intact.

Drop the corresponding entry from docs/resources/known-issues.md.

- Store local catalog as SQLite only
  ([`4718083`](https://github.com/queria-io/fdl/commit/47180837b2c5c2c30062248ced0b8cb5165b3c9c))

The local DuckLake catalog is now always ``ducklake.sqlite``. This lets multiple processes
  read/write the catalog concurrently (DuckDB file locking rejects a second opener with LockError,
  while SQLite uses OS-level locking with snapshot isolation).

Remote catalogs continue to ship as ``ducklake.duckdb``: push converts SQLite to DuckDB before
  upload, and (in a follow-up commit) pull will convert DuckDB back to SQLite locally.

BREAKING CHANGE: the ``--sqlite`` CLI flag, the ``catalog`` key in fdl.toml, and the ``sqlite``
  keyword argument on ``fdl.init`` are removed. Any ``catalog`` value left in existing fdl.toml is
  silently ignored.

### Refactoring

- Extract shared ducklake catalog conversion helper
  ([`3b7ac2e`](https://github.com/queria-io/fdl/commit/3b7ac2e834c88ef2a2cfc721baeb0b2e905234f2))

Introduce _convert_ducklake_catalog as a direction-agnostic core, and rebuild
  convert_sqlite_to_duckdb as a thin wrapper on top of it. Add convert_duckdb_to_sqlite (inverse
  direction) for use by the upcoming auto-migration and pull-side conversion paths.

### Testing

- Add concurrent read/write tests for local SQLite catalog
  ([`12f4d26`](https://github.com/queria-io/fdl/commit/12f4d268ac624030f689a9427f37dc43107e3fba))

Spawn two ``fdl sql`` processes against the same SQLite catalog to verify the v0.9 improvement.
  Under v0.8's DuckDB catalog the second opener would have failed with a LockError; SQLite's
  OS-level file locking allows snapshot-isolated concurrency.

- Strengthen concurrency tests with barrier and DuckDB negative case
  ([`94c399c`](https://github.com/queria-io/fdl/commit/94c399c38669de309bb4a4906d1a3fcf971d0b47))

Spawn two attacher subprocesses behind a ready/go file barrier so that both land inside the ATTACH
  critical section simultaneously. Add a DuckDB-side test that exercises the v0.8 failure mode
  (DuckDB's exclusive file lock triggering "Conflicting lock"); if that stops failing, the
  justification for the v0.9 SQLite switch needs a fresh look.

The previous version only ran ``fdl sql SELECT`` twice with no synchronization, so overlap was
  incidental and there was no evidence that DuckDB would actually have failed.

### Breaking Changes

- ``fdl push`` on an uninitialized target now exits 1 with a helpful error instead of succeeding
  with an empty upload.


## v0.8.0 (2026-04-17)

### Chores

- Sync uv.lock with pyproject version 0.7.1
  ([`86d3a1c`](https://github.com/queria-io/fdl/commit/86d3a1cf21ea3bc8e65bbb6de6f3d2476cf35759))

### Documentation

- Describe ETag-based push conflict detection
  ([`67922dc`](https://github.com/queria-io/fdl/commit/67922dc8126448b372a74b7ff10daf13b42abe5f))

Replace the .fdl/meta.json timestamp description in the push section with the new If-Match
  precondition flow and clarify that local (non-S3) targets skip conflict detection.

### Features

- Use ETag + If-Match for push conflict detection
  ([`07aeaf0`](https://github.com/queria-io/fdl/commit/07aeaf0a702bd595891d496de49a71b78c2d17a3))

Replace the client-generated pushed_at JSON file with server-side ETag preconditions on the catalog
  object (put_object + If-Match / If-None-Match). The S3 server evaluates the precondition
  atomically, closing the TOCTOU race between check and write, removing client clock-drift
  sensitivity, and detecting direct catalog mutations such as set_option.

Local (non-S3) targets skip conflict detection entirely. The remote .fdl/meta.json object is no
  longer written or read. Legacy state files containing only {"pushed_at": ...} are treated as no
  record on read.

BREAKING CHANGE: existing users must run `fdl pull` once after upgrading, or pass `--force` on the
  next push, to initialize the new ETag-based local state.

- **cli**: Add fdl duckdb for interactive shells
  ([`2ed08b0`](https://github.com/queria-io/fdl/commit/2ed08b0126a20d6d56d408f0499566501fc44803))

Add `fdl duckdb TARGET [--read-only] [--force] [--dry-run] [--duckdb-bin PATH]` that resolves the
  target, performs the stale catalog check, builds the INSTALL / ATTACH / USE init SQL (including
  INSTALL httpfs + CREATE SECRET for S3 targets), and execs into the DuckDB CLI via os.execvp so
  that TTY, signals, and exit code are inherited. --dry-run prints shlex.join(argv) instead of
  execing.

Extract the init SQL builder as build_attach_sql() in fdl.ducklake and reuse it from
  fdl.ducklake.connect(). Paths and credentials embedded in SQL literals are single-quote escaped.
  Move shared moto/s3_project fixtures to tests/integration/conftest.py.

### Breaking Changes

- Existing users must run `fdl pull` once after upgrading, or pass `--force` on the next push, to
  initialize the new ETag-based local state.


## v0.7.1 (2026-04-16)

### Bug Fixes

- Update connect function to use catalog_path and simplify ducklake_path logic
  ([`3f56968`](https://github.com/queria-io/fdl/commit/3f5696892a2b996164d1057785cc15ed969f6223))

### Refactoring

- Storage URL handling and add remote meta key function
  ([`5638d2f`](https://github.com/queria-io/fdl/commit/5638d2f4523015f8d97b626516c469aa05e5eb50))


## v0.7.0 (2026-04-16)

### Bug Fixes

- **api**: Propagate push conflicts, move init rollback into API
  ([`c0206a3`](https://github.com/queria-io/fdl/commit/c0206a369e7d466b2763e800a6bb66c4e99e4cf1))

- fdl.push now raises PushConflictError instead of calling SystemExit, so Dagster/CI code can catch
  it. CLI wraps push/sync in try/except and translates to SystemExit(1). - fdl.init rolls back
  fdl.toml and the partially created .fdl/ directory itself when init_ducklake fails. CLI no longer
  needs its own rollback block. - Unified Raises sections across fdl.pull, fdl.push, fdl.run,
  fdl.sync, and fdl.connect docstrings. - Documented that fdl run / fdl sync execute the subprocess
  with the project root as cwd (was implicit in the feat/python-api series).

BREAKING CHANGE: fdl run (and fdl sync) now run the pipeline subprocess with the directory
  containing fdl.toml as its working directory, rather than the caller's cwd. Pipelines that relied
  on the caller's cwd for relative paths should adjust.

### Chores

- Sync uv.lock with pyproject version bump
  ([`68868c7`](https://github.com/queria-io/fdl/commit/68868c759a91761f7ecad6a423478786f38fcdd3))

### Documentation

- Document the Python API and Dagster integration
  ([`7b65815`](https://github.com/queria-io/fdl/commit/7b65815ca0107248d12bc05e07ec2b5611823066))

Add docs/reference/python-api.md (mkdocstrings-rendered reference for the six entry points) and
  docs/integrations/dagster.md (asset, ConfigurableResource, and run-script patterns). Mention the
  Python API in the home page, quickstart, README, and CLI reference, and note the fdl.toml walk-up
  lookup and fdl.init's non-idempotent behavior where relevant.

### Features

- Add Python API mirroring CLI commands
  ([`ac70ff0`](https://github.com/queria-io/fdl/commit/ac70ff0fce3fdc07af2d24bba325dd545d194368))

Expose fdl.init, fdl.pull, fdl.push, fdl.run, fdl.sync, and fdl.connect at the top of the fdl
  package so pipelines (e.g. Dagster assets) can drive DuckLake catalogs without spawning a CLI
  subprocess. Each function mirrors its CLI counterpart and accepts an optional project_dir keyword
  that falls back to find_project_dir() when omitted. __all__ is set so IDE completion and strict
  re-export checkers treat these six names as the public surface.

### Refactoring

- Thread project_dir through internal modules
  ([`2516d66`](https://github.com/queria-io/fdl/commit/2516d669dc02ea2bb33838020964ddec2c4e4a50))

Add an optional project_dir keyword to do_pull, pull_if_needed, do_push, run_command,
  ducklake.connect, and the meta helpers so every internal call-chain can resolve fdl.toml against
  an explicit project root instead of Path.cwd(). run_command also inherits project_dir as the
  subprocess cwd. No behavior change when project_dir is not provided — find_project_dir returns the
  nearest ancestor with fdl.toml, matching the previous cwd assumption.

- **cli**: Delegate CLI handlers to the public Python API
  ([`1f58600`](https://github.com/queria-io/fdl/commit/1f586001aab5fcfaebb349f883f8416604d5ba02))

Rewrite fdl pull, push, run, sync, and init as thin wrappers around the new fdl.pull / fdl.push /
  fdl.run / fdl.sync / fdl.init entry points. Keep CLI-only responsibilities (interactive prompts,
  ValueError -> BadParameter conversion, exit-code transport) in cli.py, and move the "--- pull: ...
  ---" / "Already up to date" / "skipping push" console messages into the API so Python callers see
  the same output.

- **config**: Auto-detect project_dir by walking up to find fdl.toml
  ([`2342b27`](https://github.com/queria-io/fdl/commit/2342b2783d2f97322e68bcb040dfbd6a622a20c6))

Add find_project_dir() and switch default resolution in datasource_name, catalog_type,
  resolve_target, target_s3_config, target_public_url, target_command, and project_config_path from
  Path.cwd() to the nearest ancestor that contains fdl.toml. Enables running fdl from subdirectories
  and lets the upcoming Python API be called from any cwd.

### Testing

- Cover Python API and find_project_dir walk-up behavior
  ([`b7818be`](https://github.com/queria-io/fdl/commit/b7818bec263de4221b193bd15021d7e2e246f167))

Add tests for the six public entry points (init/pull/push/run/sync/connect), including a local
  roundtrip, cross-cwd use with explicit project_dir, required target arg, exit-code handling,
  sync-skip-on-failure, the fdl.toml command fallback, connection close on context exit, and the
  __all__ surface. Cover find_project_dir with cwd, walk-up, closest-match, missing-file, and
  explicit-start cases.

### Breaking Changes

- **api**: Fdl run (and fdl sync) now run the pipeline subprocess with the directory containing
  fdl.toml as its working directory, rather than the caller's cwd. Pipelines that relied on the
  caller's cwd for relative paths should adjust.


## v0.6.0 (2026-04-04)

### Features

- Add fdl sync command
  ([`777528c`](https://github.com/queria-io/fdl/commit/777528c0579b19306e067fb6a6bc1e6105504325))

Combines run and push into a single command to prevent forgetting to push after running a pipeline.

Both fdl run and fdl sync read command from fdl.toml when no explicit -- COMMAND is given. Lookup
  order: targets.<name>.command → top-level command.

- **run**: Auto-pull catalog before command execution
  ([`4045f61`](https://github.com/queria-io/fdl/commit/4045f615941156d996cdf631b279ecf0680f013f))

fdl run でコマンド実行前にカタログの同期状態を確認し、 必要に応じて自動的に pull する。

判定条件: - ローカルカタログが存在しない - meta.json がない (pull/push されたことがない) - リモートの方が新しい (pushed_at 比較)

### Refactoring

- **pull**: Extract do_pull/pull_if_needed and add --force flag
  ([`128d063`](https://github.com/queria-io/fdl/commit/128d06349d980ddf26a98bddc8015848c738c564))

pull コマンドのS3/ローカル分岐ロジックを do_pull() に抽出し、 同期判定ロジックを pull_if_needed() に切り出した。

pull はデフォルトで最新の場合スキップし、--force で強制再ダウンロード。


## v0.5.7 (2026-04-02)

### Bug Fixes

- Use CREATE SECRET for S3 configuration in DuckDB
  ([`410fac3`](https://github.com/queria-io/fdl/commit/410fac3ea06667b15c0bbe98a37b3be619eb962c))


## v0.5.6 (2026-04-02)

### Bug Fixes

- Log catalog path on every fdl run
  ([`1e04295`](https://github.com/queria-io/fdl/commit/1e04295b33f4cb6fd1f9dba8baa39542d4f6eae5))

- Set PYTHONUNBUFFERED environment variable in run command
  ([`ea07bf7`](https://github.com/queria-io/fdl/commit/ea07bf708e7b51db9a948114cce9ff96ecca8e50))


## v0.5.5 (2026-04-02)

### Bug Fixes

- Support sqlite catalog type in fdl run auto-init
  ([`eb7d6f7`](https://github.com/queria-io/fdl/commit/eb7d6f78b069bc2135ba00df22e5c3c8929df399))

Read catalog type from fdl.toml to correctly initialize sqlite catalogs for dlt-based datasets. Also
  fall back to fdl.toml when auto-detecting catalog path for new targets.

### Chores

- Sync uv.lock
  ([`171f4b9`](https://github.com/queria-io/fdl/commit/171f4b922ddc2516823dd2e11b479a4b0305e305))


## v0.5.4 (2026-04-02)

### Bug Fixes

- Auto-initialize catalog on first fdl run for a target
  ([`71f2c49`](https://github.com/queria-io/fdl/commit/71f2c497b0b1611ec3cbc25d6299ffd89920f9ff))

When fdl run is invoked for a target that has no catalog yet, initialize it automatically so
  pipelines and dbt can attach without requiring a separate fdl init step.


## v0.5.3 (2026-04-02)

### Bug Fixes

- Ensure target catalog directory exists in fdl run
  ([`66868df`](https://github.com/queria-io/fdl/commit/66868df18bd8e0bb1fe69e77be2bb8fdc96609fd))

Create .fdl/{target}/ before subprocess execution so DuckLake ATTACH can create the catalog file on
  first run. Also respect FDL_CATALOG env var in connect() for pipelines that hardcode target_name.

- Respect FDL_CATALOG env var in connect()
  ([`577d924`](https://github.com/queria-io/fdl/commit/577d924419cd22cb7465c3daca57d0c5b8045f2d))

When running under fdl run, FDL_CATALOG is set to the correct target-specific path. Pipelines that
  hardcode target_name in connect() calls now use the env var instead.


## v0.5.2 (2026-04-02)

### Bug Fixes

- Isolate .fdl catalog directory per target
  ([`1b889bf`](https://github.com/queria-io/fdl/commit/1b889bfb53bb29cf1a2b81e9690731cb9f48b893))

Each target (default, local, etc.) now gets its own subdirectory under .fdl/ to prevent catalog
  state conflicts when switching between targets.

.fdl/ducklake.duckdb → .fdl/{target}/ducklake.duckdb .fdl/meta.json → .fdl/{target}/meta.json

### Chores

- Add Google Analytics to documentation site
  ([`bac7f24`](https://github.com/queria-io/fdl/commit/bac7f24a6477b6f976c93c427ff61cdcc29c0dac))

### Continuous Integration

- Fix docs workflow to watch zensical.toml instead of mkdocs.yml
  ([`6378ed3`](https://github.com/queria-io/fdl/commit/6378ed32e562967112b2d41fdffbc62d220d8282))

### Documentation

- Add semantic-release versioning rules to CLAUDE.md
  ([`dc393ad`](https://github.com/queria-io/fdl/commit/dc393ad112b08048f2bb96cb078847456ec563f6))

- Refine "Why fdl" section for clarity and conciseness
  ([`1f63113`](https://github.com/queria-io/fdl/commit/1f63113fbfaaf4ac6e971fb2ac5953ed67ffe10d))

- Rewrite README with quick start workflow and feature overview
  ([`8627c14`](https://github.com/queria-io/fdl/commit/8627c140242020b678a03a3d29714b501888b8d4))

- Update .fdl paths to reflect target-based layout
  ([`82f4872`](https://github.com/queria-io/fdl/commit/82f487277024878d6f538dc5af59ee21cb982fc5))

### Testing

- Update path assertions for target-based .fdl layout
  ([`a00c417`](https://github.com/queria-io/fdl/commit/a00c417eb342f594ccb46421ab667813bbf8f361))


## v0.5.1 (2026-03-30)

### Bug Fixes

- Correct formatting in CLI reference table
  ([`e6de3e8`](https://github.com/queria-io/fdl/commit/e6de3e8501dac9b03fd60ac1c5c07fa791aa4334))

### Chores

- Sync uv.lock with pyproject.toml version
  ([`1c4dbea`](https://github.com/queria-io/fdl/commit/1c4dbea558daeba73b95fe8b3e35a66b27b49d71))

### Documentation

- Update README formatting for documentation link
  ([`1fb8e20`](https://github.com/queria-io/fdl/commit/1fb8e2060efb293b39d2ead5d06337ee080abb35))

### Refactoring

- Replace checkpoint command with stale catalog check in fdl sql
  ([`677f23f`](https://github.com/queria-io/fdl/commit/677f23fe15b869a6e22befbff9140ab4f07797fd))


## v0.5.0 (2026-03-29)

### Build System

- Simplify dependencies and add project metadata
  ([`946e2ba`](https://github.com/queria-io/fdl/commit/946e2baf2bcf89aaaec35bc4c005bfb84d46636a))

Remove dbt-core, pydantic, jinja2, pyyaml dependencies. Add MIT license, project URLs, and authors
  to pyproject.toml. Move zensical from docs dependency group to dev.

### Chores

- Remove fdl_common dbt macros package
  ([`605a3d4`](https://github.com/queria-io/fdl/commit/605a3d403ce90ebd94c36318faa39ac16b99301e))

### Continuous Integration

- Update docs workflow to use zensical
  ([`330ab5c`](https://github.com/queria-io/fdl/commit/330ab5cc90fbfe752a7cb26d2e1bcc0d28b27594))

- Update docs workflow to use zensical
  ([`420b05b`](https://github.com/queria-io/fdl/commit/420b05b0310ebeef0bf0618a3516f16f34345f11))

### Documentation

- Add concept pages and global install instructions
  ([`35180ad`](https://github.com/queria-io/fdl/commit/35180ad2ecb0c4e3404267cd7ad148b570d2dd46))

- Add "Why fdl" page explaining the Frozen DuckLake pattern and motivation - Add Roadmap page with
  vision toward a package manager for Frozen DuckLake - Add global install instructions (uv tool /
  pipx) to quickstart

- Migrate from mkdocs to zensical
  ([`5b8359c`](https://github.com/queria-io/fdl/commit/5b8359c4e599bceeecd7b5f3fb24403746e3ccda))

Replace mkdocs-material with zensical as the documentation engine. Replace changelog symlink with
  pymdownx.snippets include.

- Rewrite documentation for target-based architecture
  ([`e48b8e3`](https://github.com/queria-io/fdl/commit/e48b8e3df00d07b30042f0a3f430e762fb460690))

Restructure docs to match new target-based config model. Migrate from mkdocs to zensical. Add guide,
  reference, and resources sections with new content.

- Update CLAUDE.md and add CONTRIBUTING.md
  ([`28d12f1`](https://github.com/queria-io/fdl/commit/28d12f1afe85d94f2249ca36c9b6c54b2c8e95fa))

- Update README, CLAUDE.md, and CONTRIBUTING.md
  ([`0c48dff`](https://github.com/queria-io/fdl/commit/0c48dff5f858e2a334a8c6744020ccb232949c85))

### Features

- Add --version flag, improve gc output
  ([`2046a11`](https://github.com/queria-io/fdl/commit/2046a11e5fdd8d6dc01949bc58ec01129bd200b0))

- Add push conflict detection and --force flag
  ([`3db0216`](https://github.com/queria-io/fdl/commit/3db0216650bc4b78479230c376de61cc37eab534))

- Track pushed_at timestamp in .fdl/meta.json (local + remote) - Push rejects when remote was
  updated since last pull - --force overrides conflict detection - Pull syncs meta.json from remote
  for next push check

- Rewrite to target-based architecture
  ([`a17d8ec`](https://github.com/queria-io/fdl/commit/a17d8ecd6648681b0acf5426f232ae00252f5abe))

Replace 3-layer config (env → workspace → user) with single fdl.toml and ${VAR} environment variable
  expansion.

BREAKING CHANGE: - `remote` renamed to `target` across all commands - `FDL_ATTACH_PATH` renamed to
  `FDL_CATALOG` - `gc` command renamed to `prune` - `fdl run` now requires TARGET argument -
  `metadata` command removed - `create_destination()` removed from ducklake module - User/workspace
  config files (~/.fdl/config, .fdl/config) no longer read

New features: - `fdl sql TARGET QUERY` — execute SQL against the catalog - `fdl init` prompts
  interactively for target config - S3Config dataclass for typed credential handling

### Refactoring

- Make load_toml strict and remove datasource_name fallback
  ([`63ca8ed`](https://github.com/queria-io/fdl/commit/63ca8ed895b6bfde79b460dcb6afa209cd1ab958))

- load_toml → _load_toml: internal function, raises FileNotFoundError - set_value: catch
  FileNotFoundError for new file creation - datasource_name: require name in fdl.toml, no directory
  name fallback

- Replace print with rich console output
  ([`3958b6b`](https://github.com/queria-io/fdl/commit/3958b6b727226cfc4ca85fcc846136927549c387))

- Replace prune with checkpoint command
  ([`6433bcd`](https://github.com/queria-io/fdl/commit/6433bcdd3c59ace27cea5588e57956477d069c7a))

- Use DuckLake CHECKPOINT statement via connect() context manager - Remove S3-only restriction,
  works on any target - Extract is_stale pure function and read_remote_pushed_at to meta.py - Add
  stale catalog check before maintenance (reuses push conflict detection)

- Unify branding to Frozen DuckLake
  ([`cd148ca`](https://github.com/queria-io/fdl/commit/cd148ca6ff0f745ef881cabe8173d64e694cee98))

- Rename "Frozen Data Lake" to "Frozen DuckLake" across all files - Normalize casing: FDL → fdl -
  Remove "Git-like" messaging - Update site_name to "fdl — Frozen DuckLake CLI"

### Testing

- Add FDL_DATA_PATH injection test
  ([`2644ae9`](https://github.com/queria-io/fdl/commit/2644ae9378446c89f6bdbcfaa02187bd1cf479e1))

Verify fdl run injects FDL_DATA_PATH ending with ducklake.duckdb.files/

- Add integration and unit tests (89 tests)
  ([`1d01ffe`](https://github.com/queria-io/fdl/commit/1d01ffeec8e2f0580bc6310c36b8a171b6e3bb23))

Integration tests (tests/integration/): - test_init: default catalog, invalid name, existing toml,
  double init, rollback, sqlite - test_config: get, set, list-all, env var reference, s3
  credentials, missing key, without init - test_sql: data persistence, invalid sql - test_run: env
  injection, no-overwrite, separator, exit code propagation - test_push: catalog copy, sqlite
  conversion, meta.json, conflict detection, force push - test_pull: catalog restore, meta.json
  sync, pull-then-push, empty target - test_prune: local target rejection, orphan deletion, dry-run
  - test_serve: CORS, range request, HEAD, OPTIONS, 404

Unit tests (tests/): - test_config: set_value, get_all, datasource_name, storage/data_path/
  catalog_path, resolve_target, target_s3_config, ducklake_url, fdl_env_dict - test_init_module:
  ducklake_data_path, default_target_url - test_s3: S3Config endpoint_host - test_serve:
  CORSRangeHandler

- Add Phase 1 pure function tests
  ([`a118610`](https://github.com/queria-io/fdl/commit/a118610fb8348579555c945967c9020de3ab6ebe))

- test_init_module.py: ducklake_data_path, default_target_url - test_s3.py: S3Config endpoint_host

- Add S3 target integration tests for push and pull
  ([`c6caf1d`](https://github.com/queria-io/fdl/commit/c6caf1ddea4a0fa15c0faaab8bc270e6024bf808))

- push uploads catalog to S3 - push conflict detection on S3 - pull restores catalog from S3


## v0.4.0 (2026-03-27)

### Continuous Integration

- Add GitHub Pages deployment workflow
  ([`ebad8ba`](https://github.com/queria-io/fdl/commit/ebad8ba244a1846a626df2da03db59c84a9d57b4))

Build and deploy docs on push to main (docs/**, mkdocs.yml, CHANGELOG.md) and manual dispatch.

### Documentation

- Add MkDocs Material documentation site
  ([`7f00206`](https://github.com/queria-io/fdl/commit/7f00206a60c1eb6cf098d5d80db8283c5ed4a051))

- mkdocs.yml with Material theme (light/dark, code copy, search) - 6 pages: index, quickstart, CLI
  reference, configuration, dlt integration, changelog - Changelog page symlinked to CHANGELOG.md -
  Update README.md with project overview and commands - Add site/ to .gitignore

- Update GitHub Pages actions and set custom site URL
  ([`5fe951b`](https://github.com/queria-io/fdl/commit/5fe951b03bc0cdac6aca1e890c2ded9026066dca))

### Features

- Add fdl gc command with --dry-run support
  ([`9e5d451`](https://github.com/queria-io/fdl/commit/9e5d451f53c1ffa488ecab564c6a0460d32f859b))

fdl gc origin --dry-run # list orphaned files and sizes fdl gc origin # interactive deletion with
  confirmation fdl gc origin --force # delete without confirmation fdl gc origin --older-than 7 #
  only files older than 7 days


## v0.3.3 (2026-03-27)

### Bug Fixes

- Include fdl.toml in config value resolution
  ([`2e6c921`](https://github.com/queria-io/fdl/commit/2e6c921e4835f94d54f47ff889809abf1f2ec5dc))

_get_config_value now checks project config (fdl.toml) before workspace and user config, matching
  resolve_remote's 3-layer lookup.


## v0.3.2 (2026-03-26)

### Bug Fixes

- Expand env vars in remote URLs
  ([`38341e3`](https://github.com/queria-io/fdl/commit/38341e30a2c131630b4eecfa96d28e0a84ca841c))

resolve_remote() now calls os.path.expandvars() so that fdl.toml remotes like s3://${FDL_S3_BUCKET}
  are expanded.


## v0.3.1 (2026-03-26)

### Bug Fixes

- Remove .fdl/ pre-check from pull command
  ([`4e2023b`](https://github.com/queria-io/fdl/commit/4e2023be8cf8f9e2d6d513014855134d6d520fd7))

pull.py already creates .fdl/ via mkdir(parents=True). The check broke CI where .fdl/ is gitignored
  and doesn't exist before pull.


## v0.3.0 (2026-03-26)

### Chores

- Bump frozen-ducklake to 0.2.1
  ([`b359533`](https://github.com/queria-io/fdl/commit/b3595338fa0651506c8778d32f094b7f9385d1df))

### Features

- Require fdl init before pull, remove --sqlite fallback
  ([`b21369e`](https://github.com/queria-io/fdl/commit/b21369e0d06a9977e4e2d4bba90661f551dcd01d))

pull no longer auto-initializes the catalog. Users must run fdl init first. Removes --sqlite option
  from pull.

- Rewrite fdl init with fdl.toml scaffolding and rollback
  ([`e5e6454`](https://github.com/queria-io/fdl/commit/e5e645457f4ed0ac65cbc04f9909fee9bc43805c))

- name argument required (like git init <repo>) - generates fdl.toml with name and optional catalog
  type - auto-creates .gitignore entry for .fdl/ - rolls back fdl.toml and .fdl/ on failure -
  set_value now auto-detects top-level vs sectioned keys

### Refactoring

- Move datasource/URL resolution from DatasetConfig to config module
  ([`6ff1ff2`](https://github.com/queria-io/fdl/commit/6ff1ff224eac627954cc4dd702cdae6f855eec09))

datasource_name(), public_url(), ducklake_url() are now in config.py with 3-layer resolution (env
  var → workspace → user config). DatasetConfig no longer holds public_url or ducklake_url.

- Resolve storage in create_destination, add FDL_S3_ENDPOINT_HOST
  ([`26bcec8`](https://github.com/queria-io/fdl/commit/26bcec89dcfc0a946602f2db9ef5c6ad96325091))

- create_destination defaults to config.storage() instead of hardcoded .fdl - s3_env_dict now
  derives FDL_S3_ENDPOINT_HOST (scheme-less) for DuckDB


## v0.2.1 (2026-03-26)

### Bug Fixes

- Update outdated docstring in create_destination
  ([`ad31665`](https://github.com/queria-io/fdl/commit/ad31665cf4cf9cd02bd4649ac45f16c2153629f4))

### Continuous Integration

- Merge publish into release workflow
  ([`22ba582`](https://github.com/queria-io/fdl/commit/22ba582fab145d68240605c9b68a9571492e6161))

GITHUB_TOKEN tags don't trigger other workflows. Run PyPI publish in the same job after
  semantic-release.

- Switch release to manual trigger (workflow_dispatch)
  ([`0186734`](https://github.com/queria-io/fdl/commit/01867344bcb931c7436407caefbf522afeaba22f))


## v0.2.0 (2026-03-26)

### Bug Fixes

- Allow zero version in semantic-release
  ([`074baae`](https://github.com/queria-io/fdl/commit/074baaea2e41eff15f74758c8d1e094d0d1e87d1))

- Use major_on_zero=false to stay in 0.x
  ([`edbc322`](https://github.com/queria-io/fdl/commit/edbc32267ec828ab21891981e286bc42a230d93d))

### Chores

- Update uv.lock
  ([`1331865`](https://github.com/queria-io/fdl/commit/1331865a39543392f2b74a83ce0fcc476259b1f4))

### Features

- Named remotes, fdl run/config/serve, FDL_* env vars
  ([`d749935`](https://github.com/queria-io/fdl/commit/d749935fafa493f6d5921876a51485c58f06b338))

BREAKING CHANGE: push/pull now require named remotes instead of URLs. s3_url removed from
  dataset.yml, replaced by fdl.toml remotes. DUCKLAKE_STORAGE renamed to FDL_STORAGE. S3 env vars
  prefixed with FDL_S3_.

Named remotes: - push/pull require explicit remote name (e.g. origin, local) - Remotes defined in
  fdl.toml (project), .fdl/config (workspace), ~/.fdl/config (user) - No built-in remotes; all
  user-defined via fdl config

fdl run: - Sets FDL_STORAGE, FDL_DATA_PATH, FDL_ATTACH_PATH for pipeline execution - S3 credentials
  loaded from config (env var → workspace → user) - Usage: fdl run [REMOTE] -- COMMAND

fdl config: - git config-like settings management - fdl config key value (user), fdl config --local
  key value (workspace)

fdl serve: - HTTP server with CORS + Range request support - Optional remote arg: fdl serve (project
  .fdl/) or fdl serve REMOTE

Other changes: - DIST_DIR renamed to FDL_DIR - S3 endpoint now stored with https:// scheme - gc.py:
  add OVERRIDE_DATA_PATH for v1.0 compatibility

### Breaking Changes

- Push/pull now require named remotes instead of URLs. s3_url removed from dataset.yml, replaced by
  fdl.toml remotes. DUCKLAKE_STORAGE renamed to FDL_STORAGE. S3 env vars prefixed with FDL_S3_.


## v0.1.0 (2026-03-22)

### Features

- Replace tagpr with python-semantic-release
  ([`c8e72ed`](https://github.com/queria-io/fdl/commit/c8e72eda39bc0cf978c9f32914b5122c6ab5dd24))

- Update release workflow and remove changelog
  ([`76eceb8`](https://github.com/queria-io/fdl/commit/76eceb876fbb0d262ba62c774077847c8fa60c62))
