---
title: Describe tables and columns
---

In [Build a table from CSV](/guides/csv), two towns share one postal code. A reader who joins on that code might accidentally count deliveries twice. Put this warning next to the column so it travels with the data.

## Generate a template from an existing table

After `fdl run` or from a saved commit, generate a table description file.

```sh
fdl docs init main.places
```

FDL checks column names and types and uses existing comments and dbt descriptions to create `main/places.fdl.yml`. It avoids duplicating definitions. Omit the table name to cover all tables. Existing `.fdl.yml` and `.fdl.md` files stay intact.

After editing, validate the descriptions, save a new commit and open the catalog.

```sh
fdl docs validate
fdl commit
fdl preview
```

## Edit datapackage.json

Open the file in the project root. Keep the SQL names stable and use `title` for display labels. This example uses English labels. You can write them in your readers’ language.

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "places",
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

Run `fdl build` and inspect `dist/datapackage.json`. The table still has the SQL name `main.places`. Its path points to the Iceberg metadata file and the warning stays with `postal_code`. A catalog can show it without downloading the table.

## Write one file per table

Keep the dataset title, dataset description and resource declarations in `datapackage.json`. Move the table and field titles and descriptions from the example into `main/places.fdl.yml`. Keep the field names and types in the resource so the CSV remains readable on its own.

```yaml
name: places
title: Towns
description: One row per town.
columns:
  - name: postal_code
    title: Postal code
    description: Keep leading zeros. Multiple towns can share a code.
  - name: town
    title: Town name
```

`fdl commit` matches `main/places` to `main.places` and matches columns by name. The release contains the same descriptions as the inline example. Your source files stay intact.

## Include a Markdown guide

To keep the table definition and a longer guide together, use `main/places.fdl.md` instead of the YAML file. Put the same YAML between the two delimiters.

```markdown
---
name: places
title: Towns
description: One row per town.
columns:
  - name: postal_code
    title: Postal code
    description: Keep leading zeros. Multiple towns can share a code.
  - name: town
    title: Town name
---

# Looking up a town

A lookup for `0012345` returns both East and West.
Check the town name before joining delivery records.
```

The body becomes `docs/main/places.md` in the release. The catalog uses the short `description` for the table list. Readers need only the published descriptor and guide.

## Combine with generated metadata

[Building with dbt](/guides/dbt) imports model and column descriptions from the manifest. Add missing details in the table file. Conflicting descriptions fail the build. See the [authoring rules](/reference/project).

## Where each fact belongs

| Scope | What to record |
| --- | --- |
| Dataset | Give the dataset a title and a description. Credit contributors, identify sources and state the applicable licenses. |
| Table | Explain what one row means. Record any sources and licenses specific to this table. |
| Column | Document units, codes, missing values and safe joins in the field description. |
| Keys | Declare a primary key only when it uniquely identifies each row. Use foreign keys for references to other tables. |

Use the [Data Package](https://datapackage.org/standard/data-package/) and [Table Schema](https://datapackage.org/standard/table-schema/) fields for these declarations. Keep longer examples, translations, metric definitions and notes about source models in Markdown alongside the project. Include any guides and attachments you intend to share in the release and check their links from a clean copy.

## Declared and observed coverage

A nationwide survey can have missing regions. Keep the author’s declared scope visible. Label dates and regions derived from the rows as observed coverage. A sample cannot establish complete coverage. See [table profiles](/reference/profiles) and [exporting results](/reference/storage).
