---
title: datapackage.json
---

Edit the project’s only package definition, `datapackage.json`. The following example is the result of adding the CSV in [Getting started](/getting-started).

```json
{
  "name": "places",
  "version": "1.0.0",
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

Keep `datapackage.json` and any `datapackage.lock` in version control. The lock records exact dependency selections. Exclude `.fdl/` and generated output in `dist/`.

## Names and versions

Package names, dependency aliases, schemas and table components match `^[a-z_][a-z0-9_]*$`. A table has exactly two components. The version matches `^[A-Za-z0-9][A-Za-z0-9._-]*$`. Labels compare exactly, so `1.0` and `1.0.0` differ.

## Tables

Each table occupies one entry in `resources`. Resolve `path` relative to this file. Set `format` to `csv` and list each column in `schema.fields` in header order. The UTF-8 header must have unique names.

| Type | Value |
| --- | --- |
| `string` | UTF-8 text including whitespace and leading zeros |
| `integer` | Signed 64-bit integer |
| `number` | 64-bit floating point |
| `boolean` | True or false |

An unquoted empty field is null. A quoted empty field is an empty string. Conversion errors identify the file, row and column. Correct the value or change its declared type before rebuilding.

## Build output

`fdl build` leaves the project definition intact. It generates [dist/datapackage.json](/spec/) with the same package identity, descriptions, table names and field definitions. Each resource now points to its Parquet file and records the output digest. Make changes in the project root and rebuild.
