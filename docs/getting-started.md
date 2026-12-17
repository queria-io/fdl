---
title: Getting started
---

Build a town directory from a CSV file and look up a postal code with SQL. You need only the FDL CLI. No account, Python, Rust toolchain or database server is required.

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

## Create a project

```sh
fdl init places
```

FDL creates a directory with three files.

```text
places/
├── datapackage.json
├── README.md
└── .gitignore
```

Describe the package in `README.md`. The `.gitignore` file excludes the working directory `.fdl/` and generated files in `dist/` and `site/` from Git.

[datapackage.json](/reference/project) contains the package name, the initial version and an empty list of resources.

```json
{
  "name": "places",
  "version": "1.0.0",
  "resources": []
}
```

To use an existing directory, run [`fdl init`](/reference/cli#fdl-init) inside it without arguments. FDL uses the directory name as the package name. Skip `cd places` in the next step.

## Add a table

Enter the project and create a directory for the CSV file.

```sh
cd places
mkdir data
```

Save these three lines as `data/places.csv` in a text editor.

```csv
postal_code,town
0012345,East
0012345,West
```

Give the table the name `main.places`. Set the postal code type to `string` to keep the leading zeros.

```sh
fdl add data/places.csv --table main.places --type postal_code=string
```

## Build and query

```sh
fdl build
fdl sql "SELECT town FROM main.places WHERE postal_code = '0012345' ORDER BY town"
```

Both towns share the same postal code. The query returns two rows.

```text
town
East
West
```

## Preview and export a static site

```sh
fdl preview
```

Open the printed URL, select the table and try the same SQL in the browser. Stop the preview with Ctrl+C.

```sh
fdl export --site
```

The `site/` directory contains the [same viewer](/guides/site) and the data. Serve it as a static site so readers can run SQL in their browsers.

## What to do next

The local package is in `dist/`. If you edit the CSV, run `fdl build` again to see the changes.

- [Describe the table and its columns](/guides/metadata).
- [Share the release](/guides/share).
- [Use an existing dbt project](/guides/dbt) with its own Python environment.
