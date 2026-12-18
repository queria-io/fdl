---
title: Getting Started
---

Build a catalog from the coffee shop data bundled with FDL. Explore the tables and columns in your browser, then share the dataset by URL with people who don’t have FDL installed. You need no account, Python, Rust toolchain or database server.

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

## Start with the sample project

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
├── data/
│   ├── customers.csv
│   ├── products.csv
│   └── orders.csv
└── models/
    └── sales.sql
```

The [project file](/reference/project) lists the input CSV files in `resources` and the SQL model in `fdl:build.models`.

## Build the dataset

```sh
fdl build
```

The three CSV files become four tables. The fourth, `main.sales`, contains the results of a SQL query that runs during the build.

1. FDL reads the CSV files using the column types in `resources` and creates `main.customers`, `main.products`, and `main.orders`.
2. DuckDB runs `models/sales.sql`. It joins orders to products on `product_id`, totals units sold and revenue for each product, and saves the results in `main.sales`.
3. FDL prepares Iceberg tables for distribution from a [single DuckLake snapshot](/concepts/storage). It verifies the schemas and data of all four tables before updating `dist/`.

### Inspect the build output

A successful build saves a commit and prints its ID. Open `dist/` to inspect the latest result.

| Path | Contents |
| --- | --- |
| `dist/datapackage.json` | Dataset name, table names, column definitions, and references to the tables |
| `dist/tables/` | Iceberg metadata identifying the files for each table and Parquet files containing the data |

Compare the [project and build copies of datapackage.json](/concepts/datasets). The project defines `main.sales` under `fdl:build.models`. The build lists it alongside the other three tables in `resources`. Readers can open the results without running `sales.sql`.

The original CSV files, SQL, and project configuration stay unchanged. In this example the build output is still local.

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

### Try a SQL query (optional)

Use the [browser’s SQL editor](/reference/catalog) to sort products by revenue. FDL.js resolves the table name and Icebird runs the query in your browser.

```sql
SELECT product, units, revenue FROM main.sales ORDER BY revenue DESC
```

`units` counts cups sold and `revenue` shows sales in dollars.

```text
product   units  revenue
Latte         3       15
Espresso      4       12
```

## Share the dataset by URL

The preview URL works only on your device. To let others open the same catalog, distribute the viewer and the data together.

Stop the preview with Ctrl+C. [Tag the commit](/concepts/versioning) you reviewed as `1.0.0` and export the catalog and data.

```sh
fdl tag 1.0.0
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

- [Register a published dataset by name](/guides/registry)
- [Build a table from your own CSV](/guides/csv)
- [Use an existing dbt project](/guides/dbt)
- [Build a site from a published release](/guides/site)
- [Query a dataset directly from DuckDB](/integrations/duckdb)
