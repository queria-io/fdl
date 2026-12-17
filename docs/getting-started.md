---
title: Getting started
---

Build a coffee shop database, check sales with SQL and export a static site that readers can query in their browsers. The FDL CLI includes the sample data. You need no account, Python, Rust toolchain or database server.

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

Open the [project file](/reference/project). The three CSV inputs are in `resources`. The `fdl:build` section points to `models/sales.sql`, which joins orders to products and calculates sales by product.

## Build the dataset

```sh
fdl build
```

The [generated descriptor](/concepts/datasets) at `dist/datapackage.json` lists all four tables in `resources`, including `main.sales`. It contains no build instructions.

## Which product earned more?

```sh
fdl preview
```

Open the printed URL in your browser, select `main.sales` and run this query in the SQL editor. You can follow this tutorial without installing DuckDB or its FDL extension.

```sql
SELECT product, units, revenue FROM main.sales ORDER BY revenue DESC
```

`units` counts cups sold and `revenue` shows sales in dollars.

```text
product   units  revenue
Latte         3       15
Espresso      4       12
```

Espresso sold more cups, but Latte earned more revenue. Stop the preview with Ctrl+C in your terminal.

## Export the static site

```sh
fdl export --site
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

Serve only the contents of `site/` over HTTP or HTTPS. Open the site and repeat the query with the preview stopped. Readers can query and download all four tables without installing FDL.

## Next steps

- [Register a published dataset by name](/guides/registry)
- [Build a table from your own CSV](/guides/csv)
- [Use an existing dbt project](/guides/dbt)
- [Build a site from a published release](/guides/site)
- [Query a dataset directly from DuckDB](/integrations/duckdb)
