# FDL · Frozen Data Lake

**Build, version, and distribute databases like static websites.**

FDL turns a directory of data and build instructions into a database you can serve as static files. Query it locally, send a release to a colleague, or host it in your own bucket. Readers run queries on their own machines. No database server or registry account is required.

[Getting started](docs/guides/static-database.md) · [日本語ガイド](docs/ja/guides/static-database.md) · [Project specification](docs/spec/projects.md) · [日本語仕様](docs/ja/spec/projects.md)

## Build your first database

Two towns share a postal code. Store the code as a string to keep the leading zeros.

```sh
pip install fdl-cli
fdl init places
cd places
mkdir -p data
cat > data/places.csv <<'CSV'
postal_code,town
0012345,East
0012345,West
CSV
fdl add data/places.csv --table main.places --type postal_code=string
fdl build
```

Query the built table:

```sh
fdl sql "SELECT town FROM main.places WHERE postal_code = '0012345' ORDER BY town"
```

```text
town
East
West
```

Run `fdl preview` to browse the data locally. Press Ctrl+C to stop the preview.

## Share a release

Everything a reader needs is in `dist/`.

```text
dist/
├── datapackage.json
└── places.parquet
```

Copy this directory to another machine or upload it to your bucket:

```sh
fdl push s3://my-bucket/places/
```

The first release lives at `s3://my-bucket/places/1.0.0/datapackage.json`. Uploading leaves access permissions unchanged. You can also [read the Parquet file directly](docs/guides/static-database.md#read-with-duckdb).

## Use it in another project

From the parent directory of `places/`, create a second project and install the local release.

```sh
fdl init directory
cd directory
fdl install ../places/dist/datapackage.json --as places
fdl sql "SELECT count(*) FROM places.main.places WHERE postal_code = '0012345'"
```

The result is `2`. The alias `places` identifies the database, `main` the schema, and `places` the table. The consumer records the exact release in `datapackage.lock`. A new upstream release leaves this result unchanged until you update the dependency.

## Learn more

- [Build, inspect, distribute and update a table](docs/guides/static-database.md)
- [Project files, command behavior and failure handling](docs/spec/projects.md)
- [DuckLake storage format](docs/spec/index.md)
- [Contributing](CONTRIBUTING.md)

## License

MIT
