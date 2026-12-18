---
title: Getting Started
---

Install a published dataset and explore it in your browser. Then build the same dataset from CSV files, publish it to queria.io and use it in another project.

> This guide describes the CLI under development. FDL 0.49.1 does not support `fdl install`, `fdl preview` or `fdl publish`. `@example/coffee_shop` is a placeholder. If you don’t have a published sample, skip to [Build from the bundled CSV files](#build-from-the-bundled-csv-files).

## Install FDL

Choose one method. The official installer detects your OS and processor, downloads the matching binary and verifies its checksum before installing it in a user directory. It requires no administrator privileges.

### macOS and Linux

```sh
curl -fsSL https://fdl.queria.io/install.sh | sh
```

### Windows (PowerShell)

```powershell
irm https://fdl.queria.io/install.ps1 | iex
```

### Homebrew

```sh
brew install queria-io/tap/fdl
```

### Manual installation

Download the archive for your OS and processor from [GitHub Releases](https://github.com/queria-io/fdl/releases/latest). Extract it and add the directory containing `fdl` (`fdl.exe` on Windows) to your `PATH`.

### Verify the installation

Open a new terminal if you changed your `PATH`. Check that the terminal can find FDL.

```sh
fdl --version
```

If you see an unexpected version, use `command -v fdl` on macOS or Linux, or `where.exe fdl` on Windows, to check which executable runs first.

To update the CLI, run [`fdl self update`](/reference/cli#fdl-self-update) for an installer-managed copy or `brew upgrade fdl` for Homebrew.

## Install a published dataset

Create a project called `report` to analyze coffee shop sales. Replace `@example/coffee_shop@1.0.0` with the name and version of a copy of the sample published to the [registry](/concepts/registries).

```sh
fdl init report
cd report
fdl install @example/coffee_shop@1.0.0 --as cafe
```

`cafe` is the local alias. FDL records the version and location in [datapackage.lock](/spec/lock). When the publisher releases a new version, `report` keeps using the original until you [update the dependency](/guides/dependencies).

## Open an installed table

```sh
fdl preview
```

Open the URL in your browser. In the [catalog](/reference/catalog), select `main.sales` under `cafe` to inspect the column names and types. Each row represents one product. The publisher already built the tables, so you can skip `fdl build`.

In the SQL editor, prefix the table name with `cafe.`.

```sql
SELECT product, units, revenue FROM cafe.main.sales ORDER BY revenue DESC
```

`units` counts cups sold and `revenue` shows sales in dollars.

```text
product   units  revenue
Latte         3       15
Espresso      4       12
```

Press Ctrl+C to stop the preview. You can now use the published dataset in your project.

## Build from the bundled CSV files

The remaining steps are for publishers. If you are in `report/`, run `cd ..` to return to its parent directory.

```sh
fdl init --example
cd coffee_shop
```

Run the command in a directory where `coffee_shop/` does not exist. FDL creates these files.

```text
coffee_shop/
├── datapackage.json
├── README.md
├── .gitignore
└── data/
    ├── customers.csv
    ├── products.csv
    ├── orders.csv
    └── sales.csv
```

The [project file](/reference/project) lists four CSV files in `resources`. The sample includes ready-made totals for units sold and revenue per product in `sales.csv`.

## Build the dataset

`fdl build` converts the four CSV files into tables, validates them and saves them together in a local commit. This step keeps the sample on your machine.

```sh
fdl build
```

1. FDL reads each CSV using the column types in `resources`.
2. It creates four tables named `main.customers`, `main.products`, `main.orders` and `main.sales`.
3. FDL prepares Iceberg tables for distribution from a [single DuckLake snapshot](/concepts/storage). It verifies the schemas and data of all four tables before updating `dist/`.

### Inspect the build output

A successful build saves a commit and prints its ID. Open `dist/` to inspect the latest result.

| Path | Contents |
| --- | --- |
| `dist/datapackage.json` | Dataset name, table names, column definitions, and references to the tables |
| `dist/tables/` | Iceberg metadata identifying the files for each table and Parquet files containing the data |

Compare the `path` for `main.sales` in the [project and build copies of datapackage.json](/concepts/datasets). It points to `data/sales.csv` in the project and to Iceberg metadata in the build. The original CSV files and project settings stay unchanged.

## Open the dataset catalog

```sh
fdl preview
```

Open the URL printed in your terminal. The catalog shows the commit ID and four tables in `coffee_shop`.

Select `main.sales` and check what each row represents. Each product has one row. The columns show the product name (`product`), cups sold (`units`), and sales in dollars (`revenue`).

You can inspect column names, types, and any [table and column descriptions](/guides/metadata) without writing SQL. When [statistics and previews](/reference/profiles) are available, you can also see row counts, null counts, and the first few rows.

### Explore tables and columns with an AI agent or another tool

The table list and column definitions you saw in the catalog are also in `dist/datapackage.json`. Try this prompt with an AI agent that can read local files.

> Read `dist/datapackage.json`. List the tables and show the column names and types for `main.sales`. Include column descriptions where available.

In your own code, find the entry in `resources` whose `name` is `main.sales`. Read its `schema.fields` to get column names and types without opening the data files.

## Choose a version to share

Stop the preview with Ctrl+C. In `coffee_shop/`, [tag the commit](/concepts/versioning) you reviewed.

```sh
fdl tag 1.0.0
```

The tag names a local commit. You can now let others install the dataset by name or share a catalog by URL.

## Publish to queria.io

Publishing to [queria.io](/integrations/queria) lets others find your dataset in the catalog and use `fdl install` just as you did at the start.

Authenticate with an account that can publish. Check the license and confirm that you can distribute all four tables and any attachments. Replace `@example` throughout with your publisher handle.

```sh
fdl publish @example/coffee_shop --tag 1.0.0 --registry https://queria.io
```

`fdl publish` sends the release selected by the tag. If you receive `pending` and a commit ID, the submission is [under review](/guides/registry). Wait for approval and deployment before continuing.

### Use the release in another project

Create a test project alongside `coffee_shop/`.

```sh
cd ..
fdl init check_release
cd check_release
fdl install @example/coffee_shop@1.0.0 --as cafe --registry https://queria.io
fdl preview
```

Open the displayed URL and check that `cafe` contains four tables. Run this query in the SQL editor. You should see Latte followed by Espresso in descending revenue order.

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC;
```

Stop the preview with Ctrl+C and run `cd ../coffee_shop` to return to your project.

## Share the catalog by URL (optional)

To let people browse the catalog, export the viewer and data from the same tag in `coffee_shop/`. You can skip publishing to queria.io for this option.

```sh
fdl export --site --tag 1.0.0
```

The viewer and all four tables are now in `site/`. The command creates local files only.

```text
site/
├── index.html
├── assets/
└── dataset/
    ├── datapackage.json
    └── tables/
```

Host only the contents of `site/` on a static host such as [GitHub Pages](/integrations/github-pages). If your site lives at `https://data.example.org/coffee_shop/`, share the URL that fits how the recipient will use the data.

- Send `https://data.example.org/coffee_shop/` to people using a browser. They can read table and column descriptions, run SQL, and download data.
- Give `https://data.example.org/coffee_shop/dataset/datapackage.json` to analysis tools or AI agents that can read JSON from a URL. They can retrieve the table names and column definitions for the same four tables.

Before sharing the link, open the hosted site with the local preview stopped and check that all four tables appear.

## Next steps

- [Registry publishing and self-hosting](/guides/registry)
- [Build a table from your own CSV](/guides/csv)
- [Generate data with external tools](/guides/scripts)
- [Use an existing dbt project](/integrations/dbt)
- [Build a site from a published release](/guides/site)
- [Query a dataset directly from DuckDB](/integrations/duckdb)
