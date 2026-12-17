---
title: Describe tables and columns
---

In [Getting started](/getting-started), two towns share one postal code. A reader who joins on that code might accidentally count deliveries twice. Put this warning next to the column so it travels with the data.

## Edit datapackage.json

Open the file in the project root. Keep the SQL names stable and use `title` for display labels. This example uses English labels. You can write them in your readers’ language.

```json
{
  "name": "places",
  "version": "1.0.0",
  "title": "Town directory",
  "description": "Example towns grouped by postal code.",
  "resources": [
    {
      "name": "main.places",
      "title": "Towns",
      "description": "One row per town.",
      "type": "table",
      "format": "csv",
      "path": "data/places.csv",
      "schema": {
        "fields": [
          {
            "name": "postal_code",
            "type": "string",
            "title": "Postal code",
            "description": "Keep leading zeros. Multiple towns can share a code."
          },
          {"name": "town", "type": "string", "title": "Town name"}
        ]
      }
    }
  ]
}
```

Run `fdl build` and inspect `dist/datapackage.json`. The table still has the SQL name `main.places`. Its path points to Parquet and the warning stays with `postal_code`. A catalog can show it without downloading the table.

## Write by hand or generate from source files

For a small project, edit `datapackage.json` directly. The example above needs no other metadata file.

For a large project, maintain descriptions next to the tables they describe. For example, a project script can read column descriptions from a dbt manifest and collect table guides from Markdown. Run the script before `fdl build` to produce the root `datapackage.json`. Keep the guide text separate from the short description readers see in a table list.

Give each field one source. If dbt owns the description of `postal_code`, edit it in the model definition. Keep manually written package metadata outside the files that your script replaces. Check the generated diff before building. Readers use the same release descriptor either way.

## Where each fact belongs

| Scope | What to record |
| --- | --- |
| Package | Give the dataset a title and a description. Credit contributors, identify sources and state the applicable licenses. |
| Table | Explain what one row means. Record any sources and licenses specific to this table. |
| Column | Document units, codes, missing values and safe joins in the field description. |
| Keys | Declare a primary key only when it uniquely identifies each row. Use foreign keys for references to other tables. |

Use the [Data Package](https://datapackage.org/standard/data-package/) and [Table Schema](https://datapackage.org/standard/table-schema/) fields for these declarations. Keep longer examples, translations, metric definitions and notes about source models in Markdown alongside the project. Include any guides and attachments you intend to share in the release and check their links from a clean copy.

## Declared and observed coverage

A nationwide survey can have missing regions. Keep the author’s declared scope visible. Label dates and regions derived from the rows as observed coverage. A sample cannot establish complete coverage. See [table profiles](/reference/profiles) and [exporting results](/reference/storage).
