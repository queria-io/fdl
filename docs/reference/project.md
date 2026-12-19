---
title: datapackage.json
---

To create a dataset, edit the project’s root `datapackage.json`. Each project defines one [dataset](/concepts/datasets). Use standard Data Package 2.0 fields for inputs and columns. FDL extensions use the `fdl:` prefix.

## Project descriptor

A plain `fdl init` creates an empty `resources` array and omits `$schema`. In [Build a table from CSV](/guides/csv), the following command registers the first input.

```sh
fdl add data/places.csv --table main.places --type postal_code=string
```

The resulting `datapackage.json` looks like this.

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "places",
  "resources": [
    {
      "name": "main.places",
      "type": "table",
      "path": "data/places.csv",
      "format": "csv",
      "schema": {
        "fields": [
          {"name": "postal_code", "type": "string"},
          {"name": "town", "type": "string"}
        ]
      }
    }
  ]
}
```

Keep `datapackage.json` and any `datapackage.lock` in version control. The lock records exact dependency selections. Exclude `.fdl/` and generated output in `dist/` and `site/`.

## How Table Schema fits in

Read the example from the outside in.

- [Data Package](https://datapackage.org/standard/data-package/) describes the whole dataset, including its name and list of resources.
- Each entry in `resources` is a [Data Resource](https://datapackage.org/standard/data-resource/). Here it identifies the CSV for `main.places`.
- The `schema` object inside that resource is a [Table Schema](https://datapackage.org/standard/table-schema/). It describes one table. Its `fields` array declares `postal_code` as a string so that `0012345` keeps its leading zeros. It can also describe constraints, primary keys and foreign keys.

Table Schema can stand alone. The Data Resource standard allows an inline object or a path or URL to a separate schema. This example uses the inline form. In SQL, `main` is the namespace containing the table.

## Names and versions

Dataset names, dependency aliases, schemas and table components match `^[a-z_][a-z0-9_]*$`. A table has exactly two components.

Omit `version` from the project descriptor. FDL ignores any existing value when distributing the dataset. Use [`fdl tag`](/concepts/versioning) to name a commit. A tag matches `^[A-Za-z0-9][A-Za-z0-9._-]*$`. Labels compare exactly, so `1.0` and `1.0.0` differ.

## Tables

Each CSV or Parquet input occupies one entry in `resources`. Set `type` to `table` and give each entry a unique `schema.table` name. Resolve `path` relative to this file. For CSV inputs, set `format` to `csv` and list each column in `schema.fields` in header order. The UTF-8 header must have unique names. For Parquet, use `format: parquet`.

Use the standard [Table Dialect](https://datapackage.org/standard/table-dialect/) field `dialect` for CSV parsing options such as `delimiter`. These options apply only to the source CSV.

| Type | Value |
| --- | --- |
| `string` | UTF-8 text including whitespace and leading zeros |
| `integer` | Signed 64-bit integer |
| `number` | 64-bit floating point |
| `boolean` | True or false |

An unquoted empty field is null. A quoted empty field is an empty string. Conversion errors identify the file, row and column. Correct the value or change its declared type before rebuilding.

## fdl:scripts

In [Generate a CSV with a script](/guides/scripts), the `town_counts` project adds this property alongside `resources`. Omit it if the input files already exist.

```json
{
  "fdl:scripts": {
    "build": "python3 count_towns.py"
  }
}
```

Set the resource’s `path` to the output file, `town_counts.csv`. The `fdl build` command runs the `build` script once before import. Use `fdl run build` to run just the script or `fdl commit` to import and validate existing files without running scripts.

Commands run in the platform shell from the project root. Install the tools yourself and review commands and referenced code before building someone else’s project. Release descriptors omit `fdl:scripts`.

## fdl:dependencies

Installing a dataset does not add it to your release’s dependencies. To distribute a reference to the sales data from another project, first install it with an explicit version and alias.

```sh
fdl install example/coffee_shop@1.0.0 --as cafe
```

Add this property alongside `resources` in the project descriptor. The key is the SQL alias and the value is `handle/dataset@version`.

```json
{
  "fdl:dependencies": {
    "cafe": "example/coffee_shop@1.0.0"
  }
}
```

The build checks each declaration against [datapackage.lock](/spec/lock) and stops on missing or mismatched entries. In the release, each declared alias maps to an object containing `publisher`, `name`, `version`, an immutable HTTPS descriptor URL (`descriptor`) and `hash`.

## Optional table files

For an input or output table named `SCHEMA.TABLE`, use at most one of these paths relative to the project root. See the [metadata guide](/guides/metadata) for an example.

- `SCHEMA/TABLE.fdl.yml` contains a YAML mapping.
- `SCHEMA/TABLE.fdl.md` uses the same mapping as YAML front matter. The remaining Markdown is the guide at `docs/SCHEMA/TABLE.md` in the release.

The mapping names the table with `name: TABLE`. Its optional `title` and `description` apply to the resource. Each entry in `columns` names an existing field and supplies its optional `title` and `description`. Match by name and preserve the field order and types in `schema.fields`.

Fail the build on unknown tables or fields, mismatched names, duplicate keys or column entries, both file variants for one table, or a guide path collision. Equal declarations in JSON and YAML are accepted. Conflicting values fail with both source paths and the field name. These files are FDL authoring inputs. The release stores the merged descriptions in standard Data Package fields.

## Build output and release descriptor

Both `fdl build` and `fdl commit` write the latest committed tables to `dist/datapackage.json`. Each `path` now points to an Iceberg metadata file relative to the descriptor. The output omits the input CSV `dialect` and `fdl:scripts`.

Running `fdl tag 1.0.0` leaves `dist/datapackage.json` unversioned. Selecting that tag with `fdl publish` or `fdl export --site` writes `"version": "1.0.0"` into the [release descriptor](/spec/).

This sales table entry comes from `resources` in the [coffee_shop release descriptor](/examples/coffee_shop/1.0.0/datapackage.json). The `hash` and optional `bytes` give the SHA-256 and byte count of the metadata file at `path`.

```json
{
  "name": "main.sales",
  "type": "table",
  "format": "iceberg",
  "path": "tables/main/sales/metadata/00001.metadata.json",
  "hash": "sha256:595875cf946d049a23deeacbf91694263d15a634d969d291f571dd6531058501",
  "bytes": 1244,
  "schema": {
    "fields": [
      {
        "name": "product",
        "type": "string"
      },
      {
        "name": "units",
        "type": "integer"
      },
      {
        "name": "revenue",
        "type": "integer"
      }
    ]
  }
}
```
