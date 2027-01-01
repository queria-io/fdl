---
title: Publishing
description: Each step from fdl init to fdl publish, hosts on S3-compatible storage, and descriptions of tables and columns.
---

Publishing takes three steps in the dataset directory:

| Step | Command | What it changes |
| --- | --- | --- |
| Make the dataset | `fdl init` | The dataset directory |
| Add or build tables | `fdl table add`, or a build with DuckLake | The dataset directory |
| Publish a version | `fdl publish -m "..."` | Freezes a commit in `.fdl/`, uploads to the host, and updates the version list |

When you want to inspect changes before publishing, or publish data and metadata separately, run `fdl commit` and `fdl push` on their own before `fdl publish`.

[Getting started](/getting-started) walks through these commands on a local folder.

## The dataset directory

Start in an empty folder. Save the [sample CSV](/getting-started#make-a-dataset) as `sales.csv` in it.

```sh
fdl init --name shop
```

`fdl init` writes `datapackage.json`, `README.md` and `.gitignore`. Keep the directory in version control.

`datapackage.json` is the source of the dataset: its name, its permanent ID (`id`), its tables, and the hosts to publish to. Keep `id` as it is. The dataset ID and the qualified table name determine the UUID of each Iceberg table, and `fdl commit` stops without it. Renaming the dataset keeps the UUIDs.

`.fdl/` holds the commits made in this directory. `.gitignore` leaves it out of version control.

## Tables

`fdl table add FILE` imports a CSV, JSON or Parquet file as a table, and prints its name and columns. You can import the file without specifying names or types. By default, the table takes the name of the file, in the schema `main`, and FDL finds the types from the values. To decide yourself, name the table and the types:

```sh
fdl table add sales.csv --name main.sales --type store=string --type amount=number
```

- `--name` takes `TABLE` or `SCHEMA.TABLE`. For example, `shop.sales` puts the table in the `shop` schema. Choose it before you publish: to readers, another name is another table
- `--type` takes `string`, `integer`, `number`, `boolean`, `date`, `datetime`, `time` or a type of DuckDB, such as `decimal(10,2)`
- A column of a CSV file with numbers that start with 0, such as `01100`, is text. A column that is text stays text when you import the table again

For text that is not UTF-8, pass its encoding, such as `--encoding shift_jis`.

`fdl table remove TABLE` takes a table out of the next commit. Its Parquet file stays in `tables/`, and the versions already published keep the table.

Schema and table names must match `[a-z_][a-z0-9_]*`. Columns keep their source names, including uppercase and Japanese characters.

You can [commit DuckLake tables directly](/guides/publishing#build-on-a-ducklake-catalog). To build tables with dbt, see [Publish a dbt model](/guides/dbt).

## Hosts

A host is where a dataset is published. Each one has a reader URL and a writable store. `fdl host add` writes them under `fdl:publish` in `datapackage.json`:

```sh
fdl host add site --name local
```

The second host is optional. For S3, replace the bucket, prefix and reader URL with your own.

```sh
fdl host add s3://example-bucket/samples/shop/ --url https://data.example.org/samples/shop/ --name remote
```

With both hosts, this part of `datapackage.json` looks like this:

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
- `fdl host add` names the host `default` if you omit `--name`
- `--to` selects a host. FDL uses the only host or, with several hosts, the one named `default` if you omit `--to`

A public dataset can also be published on GitHub Pages: see [Publish on GitHub Pages](/guides/github-pages).

### Static catalog sites and metadata export

FDL core publishes machine-readable FDL manifests and Iceberg v3 metadata without generating a root `index.html` page. To export normalized FDL metadata and documents for a separate static site or catalog generator, run `fdl export --out-dir DIR` (or `fdl export --meta-only` before data files exist).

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

The store must support conditional PUT. FDL stops if the store rejects a conditional write as unsupported. `fdl push` and `fdl publish` require read and write permissions on the dataset prefix. Amazon S3 also needs list permission, since it answers 403 instead of 404 for a missing file without it. `fdl repair` requires list permission, and `fdl expire` list and delete permission.

## Publish

Set `FDL_AUTHOR_NAME` to the author name you want readers to see, or set Git’s `user.name`.

```sh
fdl publish --to local -m "Add the December sales"
```

`fdl publish` commits changes from the source (continuing from the host's latest version), uploads the data, Iceberg v3 metadata, and commit manifest, assigns the next SemVer version, and updates `datapackage.json`. When nothing changed since the latest version, it prints `nothing to publish` and exits with code 0.

The message is optional; repeat `-m` to add paragraphs. The author's name comes from `FDL_AUTHOR_NAME`, or else Git's `user.name`. Commit manifests are public, so FDL never copies Git's `user.email` (set `FDL_AUTHOR_EMAIL` to include an address).

While creating the commit, FDL also checks:

- It records the SHA-256 of every data file, so that anyone can tell whether a file is what the author published
- It checks declared primary keys against the data, and stops if a key repeats or has an empty column
- It warns when a table has fewer than half of the rows of the previous commit, or when a column that had values is now empty in every row
- It computes a [profile](/guides/reading#profiles) for each visible table with the row count, column statistics and up to 10 sample rows

When `fdl publish` also pushes a commit, it holds one writer lock across both steps. The first completeness check can reuse metadata read back during the push and size checks of existing files under that lock. FDL still checks newly uploaded data and profile files. A separate publish command or a retry after a version list conflict checks the files again.

If pushing or publishing fails after the commit is created, FDL keeps the commit locally and prints its ID in the error. Running `fdl publish` again finishes pushing and publishing that same commit.

On SIGINT or SIGTERM (Ctrl+C or Ctrl+Break on Windows), FDL stops starting writes, waits for in-flight writes to finish, releases the lock and exits with an error. Completed writes remain in place. If a forced exit or a network failure prevents release, follow the steps below.

Local stores create `.fdl-publish.lock` at the root while writing. If a crash leaves the file behind, confirm that all writing has stopped before removing it.

On S3, run `fdl unlock --to HOST` to inspect the owner UUID, acquisition time and origin. The origin includes the process ID and the first available value from `FDL_WRITER_ID`, `GITHUB_RUN_ID` and the OS name. Use a public job label for `FDL_WRITER_ID` since the object may be publicly readable.

Only after confirming that the process or job has stopped and no writes are in flight, run `fdl unlock --to HOST --stopped-owner UUID`. Recovery fails if the owner differs or the lock changes during the 30-second check. A network outage or a paused process can interrupt heartbeats, so the time alone cannot establish that the writer is dead. Recovery only reads the lock and issues a conditional PUT. It requires no list or delete permissions.

To publish the same commit to the S3 host as well, run:

```sh
fdl publish --to remote
```

## Review before publishing (`commit` and `push`)

When you want to inspect the diff or check warnings before readers see a new version, or publish data and metadata separately, run `fdl commit` and `fdl push` on their own:

```sh
id=$(fdl commit --to local -m "Add the December sales")
fdl diff --to local latest "$id"
fdl push --to local "$id"
fdl publish --to local "$id"
```

- `fdl commit` freezes the tables and descriptions and prints the commit ID (or `nothing to commit` when unchanged). Pass `--to HOST` in a fresh checkout without `.fdl/` so the commit continues from that host's latest version
- `fdl push` uploads the data, Iceberg v3 metadata, and commit manifest without assigning a version number, so readers of the latest version do not see it yet
- Running `fdl publish` without `-m`, `--data-only`, `--meta-only`, or a `COMMIT` ID publishes an unpublished local `HEAD` commit (such as one from `fdl commit` or `fdl restore`) and warns on stderr if the source has uncommitted changes
- You can pass `--data-only` or `--meta-only` directly to either `fdl publish` or `fdl commit` to publish data and descriptions separately

### Commit only the data or only the descriptions

Use `--data-only` in a scheduled job to update the data and keep descriptions edited elsewhere. With `--meta-only`, you can edit descriptions without the data files.

Choose one command. Each takes the part you change from the dataset directory and the other part from the latest version on the host.

```sh
fdl commit --to local --data-only
fdl commit --to local --meta-only
```

Both need a published version, so make the first commit without them. `fdl publish` refuses such a commit if the latest version on the host has changed since: make the commit again.

## Describe the dataset

See [Metadata and catalog authoring](/guides/metadata) for a full guide (including keys, metrics, built-in licenses, and standalone `fdl export`) and [JSON Schemas for descriptions](/reference/descriptions) for the schema URLs.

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
$schema: https://fdl.queria.io/schemas/v2/table.json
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
```

`fdl check` reports conflicting definitions, unknown tables and columns, and invalid values, then lists the documents, tables, guides, and keys that readers will get. Errors stop a commit. Warnings do not. The command changes nothing.

Tables without descriptions are listed by default. To leave them out of listings, add `"fdl:undescribed": "hidden"` to `datapackage.json`. Hidden tables can still be queried.

### Licenses

Say under which license others may use the data, in `datapackage.json` or in the description of a table:

```json
{ "licenses": ["CC-BY-4.0"] }
```

Write an [SPDX identifier](https://spdx.org/licenses/). For other terms, write an object with an `id` of your own and the `url` of the terms, such as `{ "id": "city-terms", "url": "https://example.org/terms" }`. The licenses in the description of a table replace those of the dataset for that table.

`fdl check` and `fdl commit` warn about a table without a license, unless the table is hidden. Without one, others cannot tell whether they may use the data.

### Identifiers

For this example, save the following as `companies.csv` and import it:

```csv
company_id,name,parent_id
C000001,North,
C000002,South,C000001
```

```sh
fdl table add companies.csv
```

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

To use identifiers that another dataset defines, such as a shared list of municipality codes, [refer to its definitions](/guides/upstreams#entity-definitions-from-another-dataset). If your dataset has the table that lists such an identifier, give only its `name` and `register` here. The other dataset still describes it.

`fdl check` lists the identifiers that neither your dataset nor a dataset under `fdl:definitions` defines. This does not stop a commit.

### Column roles

`role` says what the values of a column are. A column has one role at most. Leave it out for free text, URLs and other columns that fit none.

| `role` | Values | Properties to add |
| --- | --- | --- |
| `entity` | Identifiers, or their names | `entity` (required). `form: name` if the values are names |
| `time` | Years, dates, times | `granularity`, such as `year`, `month` or `day` |
| `category` | A limited set of values, such as an industry | |
| `measure` | Quantities | `unit`, and `aggregate`: `sum`, `average`, `min`, `max`, or `none` if rows cannot be combined |

```yaml
table: main.sales
columns:
  - { name: city_code, role: entity, entity: example.city }
  - { name: city_name, role: entity, entity: example.city, form: name }
  - { name: year, role: time, granularity: year }
  - { name: industry, role: category }
  - { name: sales, role: measure, unit: JPY, aggregate: sum }
```

You can leave out `role` if one of the properties above tells it, as in `entity: example.city`. `fdl check` reports a column whose properties belong to different roles. Columns with `form: name` do not hold identifiers, so do not join on them.

A `unit` can have a text for each language, such as `{ en: people, ja: 人 }`. Write calculations over several columns, such as ratios, in `metrics`.

### Relations

`relations` says how two columns with an `entity` relate, in the same table:

Save this as `docs/companies.fdl.yml` to assign the identifier to both columns:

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

## Build on a DuckLake catalog

Use a separate dataset for this example. Start in another empty folder. Replace the bucket, prefix and URL with your own.

```sh
fdl init --name orders
fdl host add s3://example-bucket/samples/orders/ --url https://data.example.org/samples/orders/ --name remote
```

A dataset built with [DuckLake](https://ducklake.select/) can be committed as it is. In `datapackage.json`, point `fdl:ducklake` at the catalog database and say where DuckLake's data path is on the host:

```json
"fdl:ducklake": { "catalog": "metadata.db", "path": "tables/" }
```

`fdl commit` reads the latest snapshot of the catalog and makes one table per DuckLake table, named `<schema>.<table>`. The data files are referenced where DuckLake wrote them, so they must already be on the host or in the dataset directory.

- Write with `DATA_INLINING_ROW_LIMIT 0`. Tables with rows or deletions inlined in the catalog are refused
- Integers wider than 64 bits and `UBIGINT` have no Iceberg type. Cast them to `BIGINT` or `DECIMAL`
- A table is refused if a column was added to it with a default value. Create the table again with the column
- Partitioned tables are written as unpartitioned Iceberg tables

Run this in DuckDB with an S3 secret for the bucket. DuckDB writes the data files to the host. Close DuckDB before committing.

```sql
ATTACH 'ducklake:metadata.db' AS lake
  (DATA_PATH 's3://example-bucket/samples/orders/tables/', DATA_INLINING_ROW_LIMIT 0);
CREATE TABLE lake.main.orders AS SELECT 1 AS id;
```

```sh
fdl publish --to remote
```

### Build on the published version

A build that only adds or replaces some rows needs the DuckLake catalog that the last build left. Each commit can keep a copy of the catalog on the host. The copy is as public as the data, including the SQL of views and macros.

`fdl ducklake fetch` puts the copy where `fdl:ducklake` names the catalog, so a fresh checkout, such as one in CI, can continue the build. For this example, copy `datapackage.json` and `README.md` to another empty folder and run this there:

```sh
fdl ducklake fetch --to remote
```

`fdl ducklake fetch` takes the latest version unless you name another. It never overwrites a catalog. If nothing is published yet, it says so and succeeds.

The data files stay on the host, and the build may write new ones straight there. DuckDB reads and writes those files with its own credentials. Set up the S3 secret again in DuckDB. Attach the fetched catalog with the URL of the host's data path and add a row.

```sql
ATTACH 'ducklake:metadata.db' AS lake
  (DATA_PATH 's3://example-bucket/samples/orders/tables/', OVERRIDE_DATA_PATH true, DATA_INLINING_ROW_LIMIT 0);
INSERT INTO lake.main.orders VALUES (2);
```

Close DuckDB and publish the update:

```sh
fdl publish --to remote
```

### Reuse remote files during a commit

For an initial DuckLake commit against S3, set `FDL_SCAN_TEMP_DIR` to an existing private directory with space for all data and delete files. FDL streams each object while computing SHA-256 and reuses the temporary copy for key checks and profiles. The copy is removed when the commit finishes or raises an error. A forced process termination may leave temporary files behind.

Without this setting, with mixed local or previously hashed inputs, or when there is insufficient space at the initial check, scans use the original storage. Leave additional free space for DuckDB and other processes.

### Limit memory for key checks and profiles

Set `FDL_SCAN_MEMORY_MIB=4096` to give each scan connection a DuckDB memory budget of 4096 MiB and use at most four threads. The value must be a whole number of MiB, at least 128. By default DuckDB chooses its own settings. A smaller budget may slow down checks and require temporary disk space. This controls DuckDB buffers, not the total process memory. Key checks remain exact.

## Check long S3 release histories

By default, FDL checks release records and lifecycle markers with individual HEAD requests. Set `FDL_LIST_RELEASES=1` for `fdl push` or `fdl publish` to use ListObjectsV2 on the dataset's `releases/` prefix when more than 16 keys need checking. FDL compares the same keys and starts a fresh listing for each check.

Enable this only if listings include **all current keys** under that prefix. A successful but stale or filtered response can hide a missing history entry. If listing is denied or pagination fails, FDL checks individual keys. A listing can transfer more bytes than HEAD requests. Leave the variable unset if your credentials or endpoint restrict listings.

## Check S3 catalog files in batches

By default, `fdl publish` checks individual files. Set `FDL_LIST_CATALOG=1` to use ListObjectsV2 for each prefix with two or more remaining existence checks. Only `catalog/<commit>/`, `rest/<commit>/v1/` and `rest/v1/<commit>/` are eligible. Data and profile sizes still require individual checks. This setting is independent of `FDL_LIST_RELEASES`.

Enable this only on stores that return current listings. A stale listing could include a deleted key and hide a missing file. On denial, invalid pagination or a missing required key, FDL checks that prefix individually. Fewer requests can still mean more response bytes or higher costs.

## Verify S3 metadata during upload

By default, `fdl push` reads back Iceberg files and pinned REST table responses for validation. This also applies when `fdl publish` pushes first. On stores that validate and return SHA-256 for conditional object creation, set `FDL_VERIFY_CATALOG_PUT=1` to parse the sent bytes locally when the response digest matches. Leave it unset if you also need to confirm that the stored objects can be read back.

Tables with delete files or geometry still use GET. FDL also reads back existing objects, responses without a full checksum and objects beyond the 8 MiB budget per push. If the endpoint rejects checksum headers as unsupported, FDL retries with a regular conditional PUT. A mismatched full SHA-256 stops the push. Data and profile checks are unchanged. This setting requires no list permission.

## Rechecking local files

By default, FDL hashes local files imported with `fdl table add` again when preparing a commit. On a trusted POSIX filesystem with reliable change times, you can set `FDL_TRUST_FILE_STAT=1` for repeated builds. Use it only when you control both the files and the local `.fdl/` directory and no other process writes during a build.

FDL records the device, inode, size, modification time and change time in `.fdl/file-stat.json` when it hashes a regular file. On a later draft, a single imported file can reuse its local parent's hash and metrics if the path, expected digest, fields and all five observations match. Missing records, changed attributes and symbolic links require reading the file. The first run may still read every file. Unset the variable to check the bytes again.

These attributes cannot prove byte equality. Coarse timestamps, a restored filesystem or a forged cache could hide a change. Leave the option off for shared storage, untrusted workspaces and independent verification. DuckLake already reuses hashes for immutable file paths. It does not depend on this option.
