---
title: fdl.toml
---

Keep `fdl.toml` and any `datapackage.lock` under version control. Exclude `.fdl/` (installed data and temporary files). Share the contents of `dist/` as a unit.

```toml
[package]
name = "places"
version = "1.0.0"

[[tables]]
name = "main.places"
source = "data/places.csv"
format = "csv"

[tables.columns]
postal_code = "string"
town = "string"
```

## Names and versions

Package names, dependency aliases, schemas and table components match `^[a-z_][a-z0-9_]*$`. A table has exactly two components. The version matches `^[A-Za-z0-9][A-Za-z0-9._-]*$`. Labels compare exactly, so `1.0` and `1.0.0` differ.

## Tables

Repeat `[[tables]]` for each table. Each entry has a unique name, a project-relative source, a format and a column map. Use a UTF-8 CSV with a header and unique column names. Preserve header order. A project that only queries dependencies can omit tables.

| Type | Value |
| --- | --- |
| `string` | UTF-8 text including whitespace and leading zeros |
| `integer` | Signed 64-bit integer |
| `number` | 64-bit floating point |
| `boolean` | True or false |

An unquoted empty field is null. A quoted empty field is an empty string. Conversion errors identify the file, row and column. Correct the value or change its declared type before rebuilding.
