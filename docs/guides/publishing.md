---
title: Publishing
description: Each step from fdl init to fdl publish, hosts on S3-compatible storage, and descriptions of tables and columns.
---

Publishing has five steps. Each one is a command, run in the dataset directory:

| Step | Command | What it changes |
| --- | --- | --- |
| Make the dataset | `fdl init` | The dataset directory |
| Add or build tables | `fdl add`, or a build with DuckLake | The dataset directory |
| Freeze | `fdl commit` | `.fdl/` in the dataset directory |
| Copy to a host | `fdl push` | The host. Readers of the latest version see no change yet |
| Give it a version | `fdl publish` | The version list on the host |

[Getting started](/getting-started) runs all five on a local folder.

## The dataset directory

`fdl init` writes `datapackage.json`, `README.md` and `.gitignore`. Keep the directory in version control.

`datapackage.json` is the source of the dataset: its name, its permanent ID (`fdl:id`), its tables, and the hosts to publish to. Keep `fdl:id` as it is. The dataset ID and the qualified table name determine the UUID of each Iceberg table, and `fdl commit` stops without it. Renaming the dataset keeps the UUIDs.

`.fdl/` holds the commits made in this directory. `.gitignore` leaves it out of version control.

## Tables

`fdl add FILE` imports a CSV, JSON or Parquet file as a table, and prints its name and columns. You need to decide nothing in advance: the table takes the name of the file, in the schema `main`, and FDL finds the types from the values. To decide yourself, name the table and the types:

```sh
fdl add sales.csv --name shop.sales --type store=string --type amount=number
```

- `--name` takes `TABLE` or `SCHEMA.TABLE`. Choose it before you publish: to readers, another name is another table
- `--type` takes `string`, `integer`, `number`, `boolean`, `date`, `datetime`, `time` or a type of DuckDB, such as `decimal(10,2)`
- A column of a CSV file with numbers that start with 0, such as `01100`, is text. A column that is text stays text when you import the table again

For text that is not UTF-8, pass its encoding, such as `--encoding shift_jis`.

`fdl remove TABLE` takes a table out of the next commit. Its Parquet file stays in `tables/`, and the versions already published keep the table.

Schema and table names must match `[a-z_][a-z0-9_]*`. Columns keep their source names, including uppercase and Japanese characters.

A dataset built with [DuckLake](https://ducklake.select/) can be committed as it is. Point `fdl:ducklake` at the catalog database and say where DuckLake's data path is on the host:

```json
"fdl:ducklake": { "catalog": "metadata.db", "path": "tables/" }
```

`fdl commit` reads the latest snapshot of the catalog and makes one table per DuckLake table, named `<schema>.<table>`. The data files are referenced where DuckLake wrote them, so they must already be on the host or in the dataset directory.

- Write with `DATA_INLINING_ROW_LIMIT 0`. Tables with rows or deletions inlined in the catalog are refused
- Integers wider than 64 bits and `UBIGINT` have no Iceberg type. Cast them to `BIGINT` or `DECIMAL`
- A table is refused if a column was added to it with a default value. Create the table again with the column
- Partitioned tables are written as unpartitioned Iceberg tables

## Hosts

A host is where a dataset is published. Each one has a reader URL and a writable store. `fdl host add` writes them under `fdl:publish` in `datapackage.json`:

```sh
fdl host add site --name local
fdl host add s3://example-bucket/samples/shop/ --url https://data.example.org/samples/shop/ --name remote
```

```json
"fdl:publish": {
  "local": { "url": "http://localhost:8000/", "store": "site" },
  "remote": {
    "url": "https://data.example.org/samples/shop/",
    "store": "s3://example-bucket/samples/shop/"
  }
}
```

- `url` is where readers get the files. A folder that you add without `--url` gets `http://localhost:8000/`, for reading it on your computer with `fdl serve`. It is written into the Iceberg metadata, so the store must be served from exactly this URL, with HTTP GET and Range requests
- `store` is where FDL writes. A relative folder is resolved from the dataset directory
- Give each dataset its own prefix
- `--to` selects a host. With a single host you need neither `--to` nor `--name`: the name is then `default`

A public dataset can also be published on GitHub Pages: see [Publish on GitHub Pages](/guides/github-pages).

### The page of a folder

`fdl publish` writes `index.html` at the root of a local folder, so that people who open the site in a browser can read about the dataset: its description, guides and license, the SQL that reads it with DuckDB, and the columns, first rows and Parquet files of each table. It shows the latest version in the language of the dataset. Hidden tables are left out.

The page has no scripts. Text from the dataset is escaped, and HTML in guides is left out. To use a page of your own, put another `index.html` there: FDL replaces only the pages that it wrote. Stores on S3 get no page.

### S3-compatible storage

Create the bucket first. Supply the credentials in the environment, and keep them out of `datapackage.json`:

| Variable | Value |
| --- | --- |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | The credentials |
| `AWS_SESSION_TOKEN` | For temporary credentials |
| `AWS_PROFILE` | Without the above, the profile of the AWS configuration to use |
| `AWS_REGION` | The region. `auto` for Cloudflare R2 |
| `AWS_ENDPOINT_URL` | Unset for Amazon S3. For another provider, the S3 API endpoint without the bucket or prefix, such as `https://<account-id>.r2.cloudflarestorage.com` |

Keys in the environment stay the same until the command ends. If temporary credentials can expire during a long push, leave `AWS_ACCESS_KEY_ID` unset and name a command that prints new ones in `~/.aws/config`. FDL runs it again before they expire:

```ini
[default]
credential_process = /path/to/print-credentials
```

The command prints JSON with `Version` (`1`), `AccessKeyId`, `SecretAccessKey`, `SessionToken` and `Expiration`, as for the AWS CLI.

```sh
fdl publish --to remote
```

The store must support conditional PUT. FDL stops if the store rejects a conditional write as unsupported.

## Commit

```sh
fdl commit -m "Add the December sales"
```

`fdl commit` freezes the tables and descriptions and prints the commit ID. The message is optional. Repeat `-m` to add paragraphs. When the tables and descriptions equal the previous commit's, FDL prints `nothing to commit`.

A commit records its time, author and message. The author's name is `FDL_AUTHOR_NAME`, or else Git's `user.name`. Commit manifests are public, so FDL never copies Git's `user.email`. Set `FDL_AUTHOR_EMAIL` to include an address.

The commit also does these checks:

- It records the SHA-256 of every data file, so that anyone can tell whether a file is what the author published
- It checks declared primary keys against the data, and stops if a key repeats or has an empty column
- It warns when a table has fewer than half of the rows of the previous commit, or when a column that had values is now empty in every row. The commit is still made: look at the warnings before you publish
- It writes a profile of each table: row count, statistics of each column and the first 10 rows

### Commit from a fresh checkout

`fdl commit` follows the last commit made in the dataset directory, which it finds in `.fdl/`. A checkout made for a scheduled job has none. Name the host there, so that the commit follows its latest version:

```sh
fdl commit --to remote
```

### Commit only the data or only the descriptions

A scheduled job that updates the data should not undo descriptions edited elsewhere. An edit of a description should not need the data. Each of these commits takes one part from the dataset directory and the other from the latest version on the host:

```sh
fdl commit --data-only
fdl commit --meta-only
```

Both need a published version, so make the first commit without them. `fdl publish` refuses such a commit if the latest version on the host has changed since: make the commit again.

## Push and publish

```sh
fdl push
fdl publish
```

`fdl push` writes the data first, then the Iceberg metadata, and the commit manifest last. Files that are already on the host are not sent again. A pushed commit has a URL of its own but no version number, and readers of the latest version do not see it. `fdl publish` pushes a commit that the host does not have, so run `fdl push` on its own when you want to look at the commit before it gets a version.

`fdl publish` checks that the host has every file of the commit at its recorded size, then adds the commit to the version list. If something is missing, nothing is published, and pushing the commit again brings it back. Publishing a commit that is already in the list returns its existing version.

Both commands accept a commit ID. Without one, they take the last commit of the dataset directory.

Two publishers at once do not overwrite each other. On S3-compatible storage, the version list is replaced only if it has not changed since it was read. A local store is locked with `.fdl-publish.lock` at its root. If a process was interrupted, confirm that no publisher is running before you remove a stale lock.

## Build on the published version

A build that only adds or replaces some rows needs the DuckLake catalog that the last build left. Each commit keeps a copy of it on the host. `fdl fetch` puts it where `fdl:ducklake` names the catalog, so a fresh checkout, such as one in CI, can write on:

```sh
fdl fetch
# Build with DuckLake here.
id=$(fdl commit --to remote)
fdl push "$id"
fdl publish "$id"
```

`fdl fetch` takes the latest version unless you name another. It never overwrites a catalog. If nothing is published yet, it says so and succeeds.

The data files stay on the host, and the build may write new ones straight there. Attach the fetched catalog with the URL of the host's data path:

```sql
ATTACH 'ducklake:metadata.db' AS lake (DATA_PATH 's3://bucket/shop/tables/', OVERRIDE_DATA_PATH true);
```

DuckDB reads and writes those files with its own credentials. Create an S3 secret in DuckDB before `ATTACH`.

The copy is as public as the data, including the SQL of views and macros.

## Describe the dataset

Add titles and descriptions to `datapackage.json`:

```json
{
  "language": "en",
  "title": { "en": "Shop", "ja": "店舗" },
  "description": "Orders and sales"
}
```

A plain string is in the dataset's `language`. An object gives translations by BCP 47 language tag.

Describe a table in a file of its own, anywhere in the dataset directory. For a table `main.sales` with a column `amount`, create `docs/sales.fdl.md`:

```markdown
---
$schema: https://fdl.queria.io/schemas/table/v1.json
table: main.sales
title: Sales
columns:
  - name: amount
    description: Total price including tax
---
Each row represents one sale.
```

The Markdown body is the guide to the table. For a description without a guide, write the YAML alone in a `*.fdl.yml` file. A schema is described the same way, with `schema: main` in place of `table:`.

```sh
fdl check
fdl preview
```

`fdl check` reports conflicting definitions, unknown tables and columns, and invalid values. Errors stop a commit. Warnings do not. `fdl preview` shows what readers will get. Neither command changes anything.

Tables without descriptions are listed by default. To leave them out of listings, add `"fdl:undescribed": "hidden"` to `datapackage.json`. Hidden tables can still be queried.

### Licenses

Say under which license others may use the data, in `datapackage.json` or in the description of a table:

```json
{ "licenses": ["CC-BY-4.0"] }
```

Write an [SPDX identifier](https://spdx.org/licenses/). For other terms, write an object with an `id` of your own and the `url` of the terms, such as `{ "id": "city-terms", "url": "https://example.org/terms" }`. The licenses in the description of a table replace those of the dataset for that table.

`fdl check` and `fdl commit` warn about a table without a license, unless the table is hidden. Without one, others cannot tell whether they may use the data.

### Identifiers

`entity` on a column names what its values identify. Columns with the same `entity` can be joined, in any dataset. Define an identifier of your own in `datapackage.json`:

```json
{
  "entities": [
    {
      "name": "example.company",
      "title": "Company",
      "pattern": "C[0-9]{6}",
      "register": { "table": "main.companies", "column": "company_id", "label": "name" }
    }
  ]
}
```

Only `name` is required. Start it with a name of your own, such as that of your organization. `register` is the table that lists the identifiers, and `label` is its column with the name of each. The register's column must have this `entity`. `pattern` is a regular expression that a whole value matches. FDL does not check the data against it.

FDL already describes some identifiers, such as `jp.city`. For these, give only `name` and `register`.

### Relations

`relations` says how two columns with an `entity` relate, in the same table:

```yaml
table: main.companies
columns:
  - { name: company_id, entity: example.company }
  - { name: parent_id, entity: example.company }
relations:
  - { subject: company_id, property: parentOrganization, object: parent_id }
```

In each row where both columns have a value, the company in `company_id` has the parent organization in `parent_id`.

`subject` and `object` are one column each, of the same table, and both need an `entity`. FDL does not check `property` against a list. Prefer a term of a public vocabulary, such as [schema.org](https://schema.org/).

### Coverage

Say which places and which period the data covers, in `datapackage.json` or in the description of a table:

```json
{
  "spatial_coverage": ["JP"],
  "temporal_coverage": { "start": "2020-04", "end": null }
}
```

`spatial_coverage` is a list of codes:

- a country, by its ISO 3166-1 alpha-2 code, such as `JP`
- a subdivision, by its ISO 3166-2 code, such as `JP-13`
- a Japanese local government, by its 6-digit code, such as `131016`
- a geographic region, by its UN M49 code, such as `001` for the world and `150` for Europe
- the European Union, by `EU`

For a group that is none of these, list its countries. `temporal_coverage` takes a year, a month or a day. Leave `end` empty while the data is still updated.

### Documents

FDL distributes these files with the data, as resources of the commit manifest:

- `README.md` in the dataset directory, the guide to the dataset
- the Markdown body of a `*.fdl.md` file
- the translations of these guides
- the files listed in `documents` of the dataset, a schema or a table, and the `image` of the dataset
- the files in the dataset directory that these Markdown files link to

`fdl check` prints every document that the next commit would distribute. Look through the list before you publish. FDL distributes documents as they are: a page of your own that shows Markdown, HTML or SVG from a dataset has to sanitize it.

### Translations of guides

Write a guide in the dataset's `language`. To translate it, put a file beside it with the BCP 47 language tag before `.md`:

```
README.md              the guide to the dataset
README.ja.md           its Japanese translation
docs/sales.fdl.md      the description of main.sales, with the guide as its body
docs/sales.fdl.ja.md   the Japanese translation of that guide
```

The tag starts with a language of two letters, so `README.old.md` is not a translation. A translation of a `*.fdl.md` file holds the text of the guide only, without front matter. A translation that Git ignores is left out with a warning.

Translations are optional. Readers show the guide where a language has no translation.

```sh
fdl check
```

```
document README.ja.md (ja of README.md)
document README.md
document docs/sales.fdl.ja.md (ja of docs/sales.fdl.md)
document docs/sales.fdl.md
descriptions checked
```

### Descriptions from dbt

To import descriptions from dbt, add `"fdl:dbt": {"manifest": "target/manifest.json"}` to `datapackage.json` and generate the manifest before `fdl check`. FDL matches models by schema and alias, and imports model and column descriptions and primary keys. Add `*.fdl.yml` to `.dbtignore` if those files are under dbt model paths.
