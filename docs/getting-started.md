---
title: Getting started
---

Build a town directory from a CSV file and look up a postal code with SQL. You need only the FDL CLI. No account, Python, Rust toolchain or database server is required.

## Install FDL

On macOS or Linux with Homebrew, run the following command.

```sh
brew install queria-io/tap/fdl
```

On Windows or without Homebrew, download the archive for your operating system and processor from [GitHub Releases](https://github.com/queria-io/fdl/releases/latest). Extract it to a permanent folder. Add the directory containing `fdl` (`fdl.exe` on Windows) to your `PATH` and open a new terminal.

Check that the terminal can find FDL.

```sh
fdl --version
```

If you see an unexpected version, use `command -v fdl` on macOS or Linux, or `where.exe fdl` on Windows, to check which executable runs first.

## Create a project

```sh
fdl init places
cd places
mkdir data
```

FDL creates [datapackage.json](/reference/project) with the name `places` and version `1.0.0`. Run the remaining commands in `places/`.

## Add a table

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

Run `fdl preview` to open the table in a browser. Stop the preview with Ctrl+C.

## What to do next

The local package is in `dist/`. If you edit the CSV, run `fdl build` again to see the changes.

- [Describe the table and its columns](/guides/metadata).
- [Share the release](/guides/share).
- [Use an existing dbt project](/guides/dbt) with its own Python environment.
