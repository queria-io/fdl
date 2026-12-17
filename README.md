# FDL · Frozen Data Lake

**Build, version, and distribute databases like static websites.**

FDL is a static database generator and package manager in development. Build a set of tables locally, put the resulting files on a static host, and let readers run their own queries. A release freezes the data people query together. A correction creates a new release.

> **Project status** — The workflow below is a design proposal. The [released CLI](docs/getting-started.md) versions DuckLake metadata. Its commands have different meanings. Do not run this example with the released CLI.

[Design](docs/concepts/static-database.md) · [日本語の設計文書](docs/ja/concepts/static-database.md) · [Current CLI reference](docs/reference/cli.md)

## From a CSV to a database

Save these two rows as `places.csv`. Both towns share a postal code. Its first two zeros matter.

```csv
postal_code,town
0012345,East
0012345,West
```

In the proposed CLI, you give the column a type once and check the result before sharing it.

```bash
fdl init places
cd places
fdl add ../places.csv --table main.places --type postal_code=string
fdl build
fdl sql "SELECT town FROM main.places WHERE postal_code = '0012345' ORDER BY town"
fdl preview
```

The query returns `East` and `West`. The preview runs locally. For this table, the entire database fits in two files:

```text
dist/
├── datapackage.json
└── places.parquet
```

Copy the directory to another computer or serve it from a static host. A reader can open the descriptor by path or URL. A registry can give it a name. No hosted account is required to build or read a local package.

## Try the file format today

The [runnable example](docs/concepts/static-database.md#read-the-files-today) creates the two files in a temporary directory, moves them, verifies the file hash, and queries the data in a fresh DuckDB connection. It uses Python and DuckDB without installing FDL.

## What belongs in a release?

- **Tables and descriptions.** A small table can be one Parquet file. A large table can refer to a retained snapshot when a reader can reproduce exactly which rows are visible.
- **Dependencies.** A derived database records the exact releases it used. Updating an upstream database does not silently change a published result.
- **Optional indexes.** A search client can use an index built for that same data. A SQL reader can still query the table without it.

The first design milestone is a portable table that a second reader can open and verify. [Read the design and acceptance criteria](docs/concepts/static-database.md).

## Using the released version

The current Python distribution, `fdl-cli`, installs the `fdl` command and the `fdl` Python package. Start with the [local walkthrough](docs/getting-started.md), [Python reference](docs/reference/python.md) or [storage specification](docs/spec/index.md).

## Earlier releases

Releases up to 0.11 were a different tool for managing a single frozen metadata file, published as `frozen-ducklake`. Their code is at the [`legacy`](https://github.com/queria-io/fdl/tree/legacy) branch.

## License

MIT
