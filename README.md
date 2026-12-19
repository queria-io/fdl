# ❄️ FDL — Frozen Data Lake

FDL turns data files into a static database. Give each table a name, build and tag a dataset and share it without running a database server. Readers query tables by name without knowing the original file paths or CSV settings. A colleague can install the exact version you used and join it with their own tables. Offline use requires local access to all referenced files.

[Getting started](docs/getting-started.mdx) · [日本語ドキュメント](docs/ja/index.md)

FDL uses DuckDB and DuckLake to build and update tables. Releases expose Apache Iceberg tables through a Data Package 2.0 descriptor. Readers need no access to the working catalog.

Each dataset project manages one dataset. [Publish a tagged release](docs/guides/registry.md) with `fdl publish example/coffee_shop --tag 1.0.0`. The [registry](docs/concepts/registries.md) has its own FDL repository. Its operator can allow direct updates to `main` or require review. Pending proposals stay private. The deployed `main` commit determines which releases readers can find and install. The CLI defaults to [queria.io](docs/integrations/queria.md). You can also [host a registry with static files](docs/guides/registry.md). Both use the same [read protocol](docs/spec/registry.md). The root `datapackage.json` lists datasets for browsing and harvesting. Each entry includes a hash so harvesters can skip unchanged version lists. Large catalogs can group entries in optional subcatalogs. Named installs go straight to the dataset’s version list, then open the selected release’s table descriptor.

In a dataset project, edit the root [`datapackage.json`](docs/reference/project.md). List the CSV or Parquet files in `resources`. If `fdl:scripts.build` is defined, `fdl build` runs that command once before importing, checking and committing the files. The [build descriptor](docs/concepts/datasets.md) in `dist/` lists finished tables without a version. Tag a commit to name it. Publishing or exporting a tagged dataset writes that name as the release version.

The FDL core and official CLI are written in Rust. The [dataset release format](docs/spec/index.md) is language-independent. Readers can open a release without installing Rust or invoking the CLI.

To generate files with [an external tool](docs/guides/scripts.md), define a command in `fdl:scripts`. Run `fdl run NAME` to execute just that command. [dbt](docs/integrations/dbt.md) is one optional example. Review unfamiliar scripts before running or building a project. Installing a release never runs scripts.

## Install FDL

On macOS or Linux, use the shell installer.

```sh
curl -fsSL https://fdl.queria.io/install.sh | sh
```

On Windows, run this command in PowerShell.

```powershell
irm https://fdl.queria.io/install.ps1 | iex
```

Open a new terminal if your `PATH` changed, then run `fdl --version`. Use `fdl self update` to update the CLI. For Homebrew and manual installation, see [Installation](docs/installation.mdx).

## Try the coffee shop example

```sh
fdl init --example
cd coffee_shop
fdl build
fdl preview
```

Stop the preview with Ctrl+C, then run `fdl tag 1.0.0` followed by `fdl export --site --tag 1.0.0` to save the viewer and all four tables in `site/`. See [Publish a dataset](docs/guides/publish.md) for the expected results.

## Build a dataset

`fdl init inventory` creates an `inventory/` directory with `datapackage.json`, `README.md` and `.gitignore`. To start inside an existing directory, run [`fdl init`](docs/reference/cli.md#fdl-init) there and skip the directory change.

In a POSIX shell, create a CSV and query it by table name.

```sh
fdl init inventory
cd inventory
printf 'item,quantity\npen,12\n' > stock.csv
fdl add stock.csv --table main.stock
fdl build
fdl preview
```

In the browser, run `SELECT sum(quantity) FROM main.stock` to get `12`. Stop the preview with Ctrl+C. Edit `datapackage.json` in the project root to change the input, column types or dataset metadata. This local build generates `dist/datapackage.json` with paths to the packaged files. Use [fdl publish](docs/guides/share.md) to publish the Iceberg metadata and referenced files at another location. The recipient needs no access to your source files or account.

Tag the commit and [publish a release](docs/guides/share.md) to a local directory. This does not change access permissions.

```sh
fdl tag 1.0.0
fdl publish ../releases/inventory --tag 1.0.0
```

To distribute a release over HTTPS, follow the [storage publication guide](docs/guides/share.md).

To share development history with collaborators, use `fdl push` and `fdl pull` against a private [repository](docs/spec/storage.md). You can publish directly from a local commit without a remote repository. Publishing to a storage path leaves the registry unchanged.

## Share a browser viewer

Run `fdl preview` to browse tables and try SQL locally. Stop it with Ctrl+C, then run `fdl export --site --tag 1.0.0`. Serve the contents of `site/` on a static host. Readers run SQL in their browsers without installing FDL. The site includes the full release by default. For large datasets, [reference a published release](docs/guides/site.md) instead.

To support `fdl install` from the site, [export with `--base-url`](docs/guides/site.md) using the final HTTPS URL.

## Use a dataset

From the inventory directory, create a report project and install the release.

```sh
cd ..
mkdir report
cd report
fdl install ../releases/inventory/versions/1.0.0/datapackage.json --as warehouse
fdl preview
```

Run `SELECT item FROM warehouse.main.stock WHERE quantity > 0` in the browser to get `pen`. Keep `datapackage.lock` with the report to record the exact release.

## Query a release directly in DuckDB

The [FDL extension for DuckDB](docs/integrations/duckdb.md) connects directly to a release without an FDL project. The extension is not yet published. With it loaded, run the following in DuckDB from the inventory directory.

```sql
ATTACH '../releases/inventory/versions/1.0.0/datapackage.json' AS warehouse (TYPE fdl);
SELECT item FROM warehouse.main.stock WHERE quantity > 0;
```

## Documentation

- [Share a release](docs/guides/share.md)
- [Install and update dependencies](docs/guides/dependencies.md)
- [CLI](docs/reference/cli.md) · [datapackage.json](docs/reference/project.md)
- [Dataset release format](docs/spec/index.md) · [Dependency lock](docs/spec/lock.md)
- [Contributing](CONTRIBUTING.md) · [MIT license](LICENSE)
