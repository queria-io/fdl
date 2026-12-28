# fdl (v2)

A Rust implementation of FDL v2. It distributes a dataset from any place that serves static files, and standard Apache Iceberg readers can query it over HTTP.

Releases of this crate are previews. The Python CLI at the repository root is the current FDL.

## Install

With [uv](https://docs.astral.sh/uv/), on Linux (glibc 2.35 or later) and macOS, x86_64 and ARM:

```sh
uv tool install --prerelease allow fdl-cli
fdl --version
```

On Windows, use it in WSL with Ubuntu 22.04 or later.

Each [release](https://github.com/queria-io/fdl/releases) whose tag starts with `cli-v` also has the binaries as archives, with their hashes in `SHA256SUMS`.

To make a release, set the version in `Cargo.toml`, merge the change, then push the tag `cli-v<version>`.

## Commands

| Command | Role |
| --- | --- |
| `fdl init` | Create datapackage.json, README.md and .gitignore |
| `fdl add FILE [--name [SCHEMA.]TABLE] [--type COLUMN=TYPE]... [--encoding ENCODING]` | Import a CSV, JSON or Parquet file as a table. The data file is named after its content. Without options, the table is named after the file and the types are found from the values |
| `fdl remove TABLE` | Take a table out of the next commit. Published versions keep it |
| `fdl host add [STORE] [--url URL] [--name NAME]` | Add a place to publish the dataset to: a folder or `s3://` address |
| `fdl host list` | List the hosts with their URLs and stores |
| `fdl check` | Validate identifiers, descriptions and table references |
| `fdl status [--to HOST]` | Show what is not committed, pushed or published yet |
| `fdl preview` | Show titles, column counts, described columns and guides |
| `fdl commit [--data-only \| --meta-only] [--to HOST] [-m MESSAGE]` | Freeze the dataset, or one part of it, into an immutable commit |
| `fdl fetch [--to HOST] [--pushed \| VERSION]` | Fetch the DuckLake catalog of a published version, or of the last pushed commit, to build on it |
| `fdl pin` | Note the latest version of each dataset that this one is built from or takes definitions from, for the next commit |
| `fdl push [--to HOST] [COMMIT]` | Copy a commit to a host and write its Iceberg metadata |
| `fdl publish [--to HOST] [--minor \| --major] [COMMIT]` | Give a commit a version and make it the latest, and push it first if the host does not have it |
| `fdl serve [--to HOST]` | Serve the local folder of a host at its URL on this computer |
| `fdl log [--to HOST \| --from URL]` | List the published versions, the newest first |
| `fdl url [--to HOST \| --from URL] [--sql] [VERSION]` | Print where to read a version, or the SQL that reads it with DuckDB |
| `fdl diff [--to HOST] OLD NEW` | Show what changed between two versions |
| `fdl restore [--to HOST] [--data-only] VERSION -m REASON` | Commit the content of an earlier version again |
| `fdl repair [--to HOST]` | Make a lost or damaged version list again |
| `fdl mirror [--per-minute N] URL DESTINATION [VERSION]` | Copy a published version to a store of your own |
| `fdl expire [--to HOST] VERSION... [--yes] [--resume]` | Delete the data of old versions |
| `fdl withdraw [--to HOST] VERSION... [-m REASON --yes]` | Delete the data of versions that must not stay public |

Run the commands in the dataset directory. To run them from elsewhere, as in scripts, pass `-C DIR` before the command, as with `git -C`.

## Try it

```sh
cargo build
export PATH="$PWD/target/debug:$PATH"
mkdir shop && cd shop
fdl init
fdl add ../sales.csv
```

Add a host. Without an argument, FDL publishes to the folder `site` in the dataset directory. Then commit and publish:

```sh
fdl host add
fdl commit -m "Update the tables"
fdl publish
fdl serve
```

The version list is at `http://localhost:8000/datapackage.json`. `fdl url --sql` prints the SQL that reads it with DuckDB:

```console
$ fdl url --sql
ATTACH 'x' AS "shop" (TYPE iceberg, ENDPOINT 'http://localhost:8000/rest', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
```

## Publication hosts

`fdl host add STORE --url URL` writes `fdl:publish` in the source `datapackage.json`. A folder without `--url` gets `http://localhost:8000/`, for `fdl serve`, and is added to `.gitignore` if it is in the dataset directory. Each host has a reader URL and a writable store. A relative folder is resolved from the source package directory. Use `store` in place of the old `dir` key.

```json
"fdl:publish": {
  "local": { "url": "http://localhost:8000/", "store": "site" },
  "remote": {
    "url": "https://data.example.org/samples/shop/",
    "store": "s3://example-bucket/samples/shop/"
  }
}
```

The reader URL must serve the same files and support HTTP GET and Range requests. It is embedded in the Iceberg metadata. Give each dataset its own prefix. Use `--to` to select a host. With no selection, FDL uses the only host or the one named `default`.

### S3-compatible storage

Create the bucket first. Supply `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `AWS_REGION` in the process environment. Set `AWS_SESSION_TOKEN` for temporary credentials. Without `AWS_ACCESS_KEY_ID`, FDL reads the AWS configuration (`~/.aws/config`, `~/.aws/credentials`, `AWS_PROFILE`), and renews temporary credentials from it before they expire. A push that takes longer than the credentials last needs this: name a command that prints new ones as `credential_process` in the configuration. Leave `AWS_ENDPOINT_URL` unset for standard S3. For another provider, set it to the S3 API endpoint without the bucket or prefix. For example, R2 uses `https://<account-id>.r2.cloudflarestorage.com` and region `auto`. Keep credentials and API endpoints out of the package.

```sh
fdl publish --to remote
```

`fdl publish` pushes the commit first if the host does not have it. `fdl push` copies a commit without giving it a version. Both commands accept a commit ID after the host selection. The store needs read and write access, and also list and delete access for `fdl withdraw` and `fdl expire`, and list access for `fdl repair`. On Amazon S3, `fdl push` and `fdl publish` need list access too, because S3 answers 403 instead of 404 for a missing file without it. Large files are written with multipart uploads. Conditional PUT support is required. FDL stops if the store rejects a conditional write as unsupported.

### GitHub Pages

A public dataset can be published on GitHub Pages, without any other service. This workflow imports a file every day and publishes a new version if it changed. The branch `site` holds the published files, and Pages serves a copy of it.

Set `url` to the address of the site, such as `https://<owner>.github.io/<repository>/`, and `store` to a folder beside the checkout:

```json
"fdl:publish": { "pages": { "url": "https://example.github.io/shop/", "store": "../site" } }
```

Under Settings > Pages, select GitHub Actions as the source. Create the branch once:

```sh
git switch --orphan site
git commit --allow-empty -m "Published files"
git push -u origin site
```

Add `.github/workflows/publish.yml` to the default branch:

```yaml
name: Publish
on:
  schedule: [{ cron: "0 3 * * *" }]
  workflow_dispatch:
permissions:
  contents: write
  pages: write
  id-token: write
concurrency: publish
jobs:
  publish:
    runs-on: ubuntu-latest
    environment:
      name: github-pages
      url: ${{ steps.deploy.outputs.page_url }}
    steps:
      - uses: actions/checkout@v5
        with: { path: source }
      - uses: actions/checkout@v5
        with: { path: site, ref: site }
      - name: Install fdl
        run: |
          gh release download cli-v2.0.0-alpha.8 -R queria-io/fdl -p fdl-x86_64-unknown-linux-gnu.tar.gz -p SHA256SUMS
          sha256sum --ignore-missing -c SHA256SUMS
          sudo tar -xzf fdl-x86_64-unknown-linux-gnu.tar.gz -C /usr/local/bin
        env:
          GH_TOKEN: ${{ github.token }}
      - name: Publish a version if the data changed
        working-directory: source
        env:
          FDL_AUTHOR_NAME: ${{ github.repository_owner }}
        run: |
          # Get the data here, for example with curl.
          fdl add sales.csv
          id=$(fdl commit --to pages)
          if [ "$id" != "nothing to commit" ]; then
            fdl push "$id"
            fdl publish "$id"
          fi
      - name: Save the published files
        working-directory: site
        run: |
          git add -A
          git -c user.name=github-actions -c user.email=github-actions@users.noreply.github.com \
            commit --amend --allow-empty -m "Published files"
          git push --force-with-lease origin site
      - uses: actions/upload-pages-artifact@v4
        with: { path: site }
      - id: deploy
        uses: actions/deploy-pages@v5
```

- The branch keeps a single commit, since FDL has its own versions. Files that `fdl expire` or `fdl withdraw` deletes therefore leave the branch too. GitHub can still serve an old commit to those who know its ID: ask GitHub Support to remove data that must not stay public
- [GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits) serves sites of up to 1 GB, with a soft limit of 100 GB of traffic a month, and Git on GitHub takes files of up to 100 MB. Delete the data of old versions with `fdl expire`, or publish larger datasets to S3-compatible storage
- Pages lets readers cache every file for 10 minutes, so a new version can take that long to appear
- If the columns of the file change, run `fdl add` in your own checkout too and commit `datapackage.json`: it holds the IDs of the columns
- Pages allows requests from web pages of other sites (CORS) and Range requests, which readers in a browser need

### The page of a folder

`fdl publish` writes `index.html` at the root of a local folder, so that people who open the site in a browser can read about the dataset: its description, guides and license, the SQL that reads it with DuckDB, and the columns, first rows and Parquet files of each table. It shows the latest version in the language of the dataset. Hidden tables are left out.

The page has no scripts. Text from the dataset is escaped, and HTML in guides is left out. To use a page of your own, put another `index.html` there: FDL replaces only the pages that it wrote. Stores on S3 get no page.

### Integrity and concurrent publishing

`fdl commit` records the SHA-256 hash of every data file, and of every file that lists deleted rows, as `hash` in `fdl:files`, so that anyone can tell whether a file is what the author published. A file of the previous commit keeps its hash. A DuckLake data file that is new and only on the host is read there by `fdl commit --to HOST`. Without `--to` it gets no hash, with a warning.

Push checks existing data against these hashes. It checks only the sizes of files without a hash and of files that the latest version or the parent commit already lists, so that a push does not read the whole dataset again. It writes data first, then Iceberg metadata, the static REST catalog, and finally the commit manifest at `commits/<ID>.json`. Paths in the manifest are relative to the dataset root. Publish compares the hosted manifest's SHA-256 with the local commit before assigning a version. It also checks that the host has every data file, list of deleted rows, profile, document and DuckLake catalog at its recorded size, and the Iceberg metadata of every table and the REST catalog. If something is missing, nothing is published; pushing the commit again brings it back. Publishing a commit already in the list returns its existing version.

Published versions stay in the root `datapackage.json`, so every number in it is reserved. S3 writes use `If-None-Match: *` for creation, except for documents, whose content the store checks against their name, and `If-Match` with the ETag for list replacement. A conflict causes FDL to read the list again and recompute the version, with up to five retries.

A local publisher exclusively creates `.fdl-publish.lock` at the store root and waits up to five seconds for another publisher. If a process was interrupted, confirm that no publisher is running before removing a stale lock.

### Repair the version list

Every publication is also recorded in `releases/<version>.json`: the entry of the version list, with the number, the commit ID, the time and the hash of the manifest. A record never changes. `fdl expire` and `fdl withdraw` add what happened later as `releases/<version>.expired.json` and `releases/<version>.withdrawn.json`. Readers need only the list.

If the list is lost or damaged, make it again from the records:

```sh
fdl repair
```

It keeps the other properties of the list if the file is still JSON. It deletes nothing. If versions had expired, it prints the `fdl expire --resume` command that deletes what may be left of their data, and nothing can be published before that.

`fdl expire` and `fdl withdraw` stop if the list lacks anything that is recorded, so that no file of a lost version is deleted. `fdl push` and `fdl publish` stop if the list lacks its newest versions or a withdrawal, so that no number is given twice and nothing withdrawn comes back. They read these records by name and do not list files. A host with versions older than these records gets them with the next `fdl publish` or `fdl repair`.

### Version numbers

The commit ID identifies the content. A version number is its label in the version list. The latest version is the one with the highest number. `fdl publish` compares the commit with the latest version and chooses the number:

| Number | Goes up when | For readers |
|---|---|---|
| Major | A table or column was removed, or a type changed | Queries need a review |
| Minor | A table or column was added, or a description changed | Queries keep working |
| Patch | Only the data changed | Queries keep working |

`--minor` and `--major` can only raise it. Use `--major` when values change their meaning while the columns stay the same.

`fdl diff` prints the changes behind the number. It takes version numbers, commit IDs and `latest`. The ID of a local commit shows what publishing it would change.

```console
$ fdl diff 1.1.0 latest
minor  main.sales.amount: description changed
patch  main.sales: data changed, 1200 to 1350 rows
```

`fdl log` lists the versions with their commit IDs, times, authors and messages, the newest first. Versions whose data was deleted are marked `(expired)` or `(withdrawn: REASON)`.

```console
$ fdl log
1.1.1  019b5cbf-…  2026-12-26T01:20:00Z  Alice
    Add the December sales
1.1.0  019b57a1-…  2026-12-25T01:20:00Z  Alice
```

### Go back to an earlier version

Versions are only added. To undo a bad one, publish the earlier content again under a new number:

```sh
fdl restore 1.2.0 -m "1.3.0 lost the rows of Hokkaido"
fdl push
fdl publish
```

`fdl restore` makes a commit that reuses the data files on the host. It records the restored commit as `fdl:restored` and needs a reason. Publish copies both to the version list, so that pages can tell readers of the versions in between. With `--data-only`, the descriptions stay those of the latest version. The dataset directory does not change: fix the source before the next `fdl commit`, which would otherwise bring the bad content back.

### Delete the data of old versions

A host keeps every version until you decide otherwise. To save storage, `fdl expire` deletes the data of versions that nobody needs any more:

```sh
fdl expire 1.2.0 1.2.1
fdl expire 1.2.0 1.2.1 --yes
```

The first command only prints what would be deleted. Deletion cannot be undone.

- The data files, delete files, profiles, documents, DuckLake catalog and Iceberg metadata of the versions are deleted, except files that a remaining version or a pushed commit without a version reads. The latest version cannot expire
- The versions stay in the list with the time in `fdl:expired`, and their manifests stay too, so `fdl diff` still works. `fdl restore`, `fdl fetch` and `fdl push` refuse them
- While files are being deleted, `fdl push` and `fdl publish` refuse to write to the host. If the command stops half way, make sure that it no longer runs and add `--resume`: it finishes the versions marked `fdl:expiring`
- The command refuses a host that also has versions of the Python CLI (`versions/`), since they may read the same files

Use `fdl withdraw` instead if the data must not stay public: manifests hold the minimum and maximum of columns.

### Delete data that must not stay public

`fdl withdraw` deletes the files of published versions, such as ones with personal data published by mistake. First publish a version without the data, since the latest version cannot be withdrawn. Then name every version that holds it:

```sh
fdl withdraw 1.2.0 1.3.0
fdl withdraw 1.2.0 1.3.0 -m "Personal data published by mistake" --yes
```

The first command only prints what would be deleted. Files that a remaining version reads are kept and listed with that version: if they hold the data, withdraw that version too. Deletion cannot be undone.

- The data files, delete files, profiles, documents, DuckLake catalog and Iceberg metadata of the versions are deleted. Commits that were pushed but have no version go too if they read a deleted file, with the files that only they read
- The versions stay in the list with the reason in `fdl:withdrawn`, and their numbers are not used again. Their messages and authors also stay, as does the reason, so leave the data out of them
- `commits/<ID>.json` is replaced by a record of the reason and the paths of the deleted files (`fdl:deleted`). `fdl push` refuses commits that read one of those paths. Mirrors can use the record to delete their copies
- If the command stops half way, run it again. Until it has finished, `fdl push` and `fdl publish` refuse to write to the host
- Caches may keep the deleted files. On S3-compatible storage, FDL lets them keep JSON files for a minute, and profiles for a year. Data files, documents and the Avro files of Iceberg have no `Cache-Control`, so the CDN decides. Purge it after withdrawing. Delete the data from the dataset directory, its `.fdl/` and other copies yourself

If the host also has versions written by the Python CLI (`versions/`), FDL warns that it does not check them: withdraw those with that CLI.

### Copy a dataset to your own store

```sh
fdl mirror https://data.example.org/ds/ s3://my-bucket/ds/
```

This copies the latest version, or the one you name, to an S3-compatible store or a local folder: its manifest, the files that the manifest names and a version list with the versions that were copied. It needs no dataset directory. Files are checked against the manifest, and the list is written last, so readers of the copy never find a version that is not complete.

- Run it again to follow the dataset. Files that are already there with the right size are skipped. If a copied version was withdrawn or expired since, its files are deleted from the copy too, unless a version that is still there reads them. Other versions stay
- It reads at most 200 files a minute from the dataset. Change this with `--per-minute`
- The Iceberg metadata is not copied, since it names the files by their full URL. Read the copy through the manifest, for example with FDL.js
- The dataset must be readable without credentials
- The destination must be empty at first. Do not push to it or put other files there

### Read the latest or a pinned version with DuckDB

`fdl url --sql` prints the statement for a dataset. It takes a host of the dataset directory, or with `--from` the URL of any dataset that can be read without credentials:

```sh
fdl url --sql --from https://data.example.org/ds/
fdl url --sql --from https://data.example.org/ds/ 1.2.0
```

The first statement reads the latest version at connection time, and the second one always reads 1.2.0. Without `--sql`, only the address is printed.

The statements attach to the Iceberg REST catalog at `<url>/rest`, or at `<url>/rest/<ID>` for one version, where `<ID>` is its commit ID in `fdl log`:

```sql
ATTACH 'x' AS current_data (TYPE iceberg, ENDPOINT '<url>/rest',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none');
ATTACH 'x' AS pinned (TYPE iceberg, ENDPOINT '<url>/rest/<ID>',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none');

SELECT * FROM current_data.main.sales;
SELECT * FROM pinned.main.sales;
```

DuckDB 1.5.0 or later can read both. Before 2.0, DuckDB finds the tables of the schema `main` only if you add `DEFAULT_SCHEMA 'main'` to `ATTACH`. `fdl url --sql` adds it if the version has a table in `main`. Leave it out for a dataset without that schema, because DuckDB 2.0 refuses to attach if the default schema does not exist.

Each schema is a single namespace. Both catalogs advertise four GET operations for listing and loading namespaces and tables. Push writes the responses under `rest/<ID>/v1/`, and the same ones under `rest/v1/<ID>/` for readers of the latest version.

In a local folder, `namespaces` cannot be both a file and a directory, so the listings are written as `index.html` in each directory, such as `namespaces/index.html`. They hold the same JSON. The web server has to answer a request for a directory with its `index.html`, directly or after a redirect that adds the slash, as GitHub Pages, `http-server` and `python -m http.server` do. A folder that is not served, with a `file://` URL, has no use for the catalog: for it, `fdl url` prints the metadata path of each table.

After updating the version list, publish conditionally writes `rest/v1/config`. Its `overrides.prefix` is the commit ID of the latest version, which clients put after `v1/`. Readers may cache this config for 60 seconds. Reattach to pick up a new version. If publish stops between the two writes, run it again to synchronize the config with the version list.

Each table can also be read without the catalog, with `iceberg_scan`. The metadata path under the version's `fdl:catalog` directory is `<schema>.<table>/metadata/v1.metadata.json`. Unqualified names use `main`.

### Commit messages and authors

Each commit records its time, author and message, as in Git.

```sh
fdl commit -m "Add the December sales" -m "Built-From: 1a2b3c4"
```

The message is optional. Use it for what the manifests do not show, such as the reason for a correction: which tables, columns and row counts changed follows from comparing two manifests. Repeat `-m` to add paragraphs; the last one can hold trailers. When the tables and descriptions equal the previous commit's, FDL prints `nothing to commit`. Only a commit without a copy of the DuckLake catalog that [readers can attach by its URL](#build-on-the-published-version) is followed by one that has it.

The author is what the committer states, not proof of who published. The name is `FDL_AUTHOR_NAME`, or else Git's `user.name`. Commit manifests are public, so FDL never copies Git's `user.email`; set `FDL_AUTHOR_EMAIL` to include an address. In a Git repository, the commit also records the checked-out commit as `fdl:gitHead`.

### Commit from a fresh checkout

`fdl commit` follows the last commit made in the dataset directory, which it finds in `.fdl/`. A checkout made for a scheduled job has none. Name the host there, so that the commit follows its latest version:

```sh
fdl commit --to production
```

The parent is then that version, files and tables that did not change keep their hashes and profiles, and FDL prints `nothing to commit` if nothing changed. Before the first publication, this is the same as `fdl commit`. `fdl commit` without `--to` reads no host.

### Commit only the data or only the metadata

A scheduled job that updates the data should not undo descriptions edited elsewhere, and an edit of a description should not need the data. Each of these commits takes one part from the dataset directory and the other from the latest version on the host.

The metadata is what authors write: titles, descriptions, licenses, keys, semantic properties, relations, metrics and which tables are hidden. Columns with their types and profiles belong to the data, since FDL reads them from it.

```sh
fdl commit --data-only
fdl commit --meta-only
```

- With `--data-only`, tables and columns that the latest version lacks bring the metadata they have in the source. A new table in a schema that the latest version hides is hidden. For other new tables, `fdl:undescribed` of the source applies
- With `--meta-only`, neither the data files nor the DuckLake catalog need to be there. Metadata of tables or columns that the latest version lacks is an error. What is missing from the source is removed. A table that was hidden and becomes visible gets a profile only if its data files are in the dataset directory

The commit records that version as `fdl:base`. `fdl publish` refuses the commit on a host whose latest version is another one, since it could undo that version: make the commit again, with `--to` if there are several hosts. The same holds for `fdl restore --data-only`.

If that part equals the one of the latest version, FDL prints `nothing to commit`. Use `--to` to select the host. Both options need a published version, so make the first commit without them.

### Properties of commits

| Property | Commit manifest | Version list |
|---|---|---|
| `created` | Time of the commit | Copied |
| `fdl:author`, `fdl:message` | Author, and message if any | Copied |
| `fdl:gitHead` | Source commit in Git, if any | |
| `fdl:restored` | Commit whose content was restored, if any | Copied |
| `fdl:base` | Commit that the other part was taken from, if any | |
| `fdl:ducklakeCatalog` | Copy of the DuckLake catalog, if the dataset has one | |
| `fdl:upstreams` | Versions of the datasets that the data was built from, if any | |
| `fdl:definitions` | Versions of the datasets that define the identifiers of columns, if any | |
| `fdl:published` | | Time of the publication |

### Commit identity

`fdl init` writes a permanent dataset ID as `fdl:id` in the source `datapackage.json`. Keep it in version control: the dataset ID and the qualified table name determine the table UUID, and `fdl commit` stops without it. Renaming the dataset keeps the UUIDs. Each commit contains only its own snapshot. The UUIDv7 commit timestamp in milliseconds supplies the snapshot ID and sequence number across all hosts. New commits advance at least one millisecond past their parent.

## Describe a dataset

Add these properties to the root `datapackage.json`, keeping the resources created by `fdl add`:

```json
{
  "$schema": "https://fdl.queria.io/schemas/dataset/v1.json",
  "language": "en",
  "title": { "en": "Shop", "ja": "店舗" },
  "description": "Orders and sales"
}
```

A plain title or description uses the dataset language (`und` if omitted). Use BCP 47 language tags for translations. The [dataset schema](schemas/dataset/v1.json) also covers sources, contributors, licenses and coverage.

Each description file identifies one schema or table. For example, put this in `docs/overview.fdl.yml`:

```yaml
$schema: https://fdl.queria.io/schemas/schema/v1.json
schema: main
title: Store records
```

For a table imported as `sales` with an `amount` column, create `docs/sales.fdl.md`:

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

The Markdown body is the guide. For a description without a guide, use just the YAML in a `*.fdl.yml` file. FDL searches recursively, skipping hidden directories, `target`, `dbt_packages`, `node_modules` and `tables`. It follows symbolic links, so datasets can share a folder of descriptions, and reads each file once. Other documents, and files that a shared guide links to, have to be in the dataset directory. Moving a file does not change its subject.

Tables without descriptions are visible by default. To hide them from listings, add `"fdl:undescribed": "hidden"` to the root `datapackage.json`. Omit the setting to keep them visible. Any other value is an error. The commit manifest holds the outcome: a table left out of listings has `"hidden": true`. Hidden tables remain queryable.

An explicit table or schema `hidden` value overrides this default. A hidden schema hides every table in it, even one with `hidden: false`. In a schema with `hidden: false`, only tables marked `hidden: true` are hidden.

To import dbt metadata, add `"fdl:dbt": {"manifest": "target/manifest.json"}` to the source package. Generate the manifest before checking. FDL matches models by schema and alias and imports model and column descriptions, primary keys, semantic properties, simple metrics and supported `config.meta` properties. For the other constraints and for tests, see [Keys](#keys). Each table also gets `source_path`, the path of its model file from the top of the Git repository, or from the dbt project outside one. Add `*.fdl.yml` to `.dbtignore` if those files are under dbt model paths.

```sh
fdl check
fdl preview
fdl commit -m "Update the tables"
```

Schema and table names must match `[a-z_][a-z0-9_]*`. Both `fdl check` and `fdl commit` enforce this rule. Columns keep their source names, including uppercase and Japanese characters. Quote identifiers in SQL when needed.

With `fdl:dbt`, each table also gets `fdl:dependsOn`: the other tables of the dataset that its model reads, such as `["main.sales"]`. A model that is not published does not appear, and the tables that it reads take its place. A change of this list makes a minor version.

With `"sql": true` in `fdl:dbt`, each table also gets `fdl:sql`, the compiled SQL of its model, so that readers can see how it was made. It is as public as the data, and dbt puts variables and paths of the build into it, so look at `compiled_code` in the dbt manifest first. Only SQL models that dbt compiled have it. A change of the SQL alone is not a change to commit: it goes out with the next one.

Define each property once across inline descriptions, files and dbt. Checks report conflicting locations, unknown subjects and columns, invalid values and document problems. Errors stop the commit. Warnings do not. A table that is not hidden and has no `licenses`, neither its own nor the dataset's, gives a warning, because others cannot tell whether they may reuse it. Neither check nor preview writes project state.

`fdl commit` also checks the declared [keys](#keys) against the data, and stops if a primary key repeats or has an empty column, if a unique key repeats, or if a foreign key has a value that the other table lacks. It names the table, the number of rows and some of the values. It reads only tables whose data, columns or keys changed since the previous commit, and checks a foreign key again when either of its tables changed. A table that it cannot read, such as one whose files are only on a host that `--to` does not name, is not checked, and `--meta-only` reads only files in the dataset directory: the commit says so and marks the table with the kinds of keys that nothing has checked, such as `"fdl:unchecked": ["primary_key", "foreign_keys"]`. The next commit with a change checks them if it can read the tables. A foreign key also counts as unchecked while the key that it refers to is. `fdl restore --data-only` does not read the data, and marks a table whose keys differ from those of the restored version. Test the other rules of your data in the build, for example with dbt.

`fdl commit` warns when a table has fewer than half of the rows of the previous commit, or when a column that had values is now empty in every row. The commit is still made, because the change can be right: look at the warnings before you publish. The second warning uses the null counts of a DuckLake catalog, and is not given when a file does not have them or when the values may be in its deleted rows.

The commit manifest holds the descriptions with their translations: those of the dataset at its root, of schemas in `fdl:schemas`, of tables in `resources` and of columns in `schema.fields`. SQL can read them:

```sql
SELECT r.name, r.title FROM (
  SELECT unnest(resources) AS r FROM read_json('http://localhost:8000/commits/<commit>.json')
) WHERE r."fdl:files" IS NOT NULL;
```

Push also writes the title and description of each table and column to the Iceberg metadata, for tools that show them: the `comment` property of the table and the `doc` of the column. Iceberg has no translations, so FDL writes the dataset's language, or the first language of a text that lacks it.

FDL skips the legacy `_tabledoc` schema in DuckLake catalogs.

### Identifiers

`entity` on a column names what its values identify, so that it joins columns with the same `entity` in any dataset. A dataset can define such identifiers with `entities` in the root `datapackage.json`:

```json
"entities": [
  {
    "name": "example.customer",
    "title": "Customer",
    "synonyms": ["client"],
    "pattern": "C[0-9]{6}",
    "register": { "table": "main.customers", "column": "customer_id", "label": "name" }
  }
]
```

- Only `name` is required. Start it with a name of your own, such as that of your organization, so that it does not clash with the identifiers of others
- `register` is the table of the dataset that lists the identifiers. `label` is the column with the name of each. Leave `register` out if no table lists them. The column has to have this `entity`
- `pattern` is a regular expression that a whole value matches. FDL does not check the data against it. Readers in other languages use it too, so avoid what only some of them support, such as `(?i)` and `(?P<name>)`
- After renaming an identifier, list its old names in `former_names`

FDL knows some [common identifiers](schemas/entities.json). For one of these, a dataset can give only `name` and `register`. For any other that the dataset does not define, FDL prints a note.

#### Use the definitions of another dataset

Name the dataset that defines the identifier in the root `datapackage.json`, run `fdl pin`, and write the name as `entity` of the column:

```json
"fdl:definitions": { "acme": "https://example.com/acme" }
```

The commit manifest records which version was used and for which names. The definitions themselves are not copied:

```json
"fdl:definitions": [{
  "entities": ["acme.customer"],
  "name": "acme",
  "url": "https://example.com/acme/",
  "fdl:id": "<dataset ID>",
  "fdl:version": "1.2.0",
  "fdl:commit": "<commit ID>",
  "hash": "sha256:<SHA-256 of the commit manifest>"
}]
```

- A dataset can consist of definitions alone: with `entities` and a `README.md`, it needs no tables. An empty DuckLake catalog is still an error
- `fdl:definitions` is separate from [`fdl:upstreams`](#build-on-other-datasets): `fdl pin` notes the versions of both, but prints catalogs only for the upstreams. If the data is built from the same dataset, name it in both
- A definition of the dataset itself comes first. If two of the datasets define a name that a column uses, `fdl check` reports an error, unless FDL knows the identifier
- Former names count too, so a column keeps its definition when the other dataset renames the identifier
- The definitions belong to the metadata: `--data-only` keeps those of the latest version and needs no `fdl pin`. `--meta-only` takes those of the last `fdl pin`, or without one, those of the latest version
- A newer version of the definitions alone is nothing to commit

### Keys

Keys say which columns identify a row, and which joins between tables of the dataset are safe:

```yaml
table: main.offices
primary_key: [office_id]
unique_keys:
  - [company_id, branch]
foreign_keys:
  - fields: [company_id]
    reference:
      resource: main.companies
      fields: [company_id]
```

- `unique_keys` lists other columns, or sets of columns, that identify a row. Rows with an empty column do not count
- `foreign_keys` says that every value of `fields` is in `fields` of the other table, so a join finds exactly one row there. Rows with an empty column refer to nothing. The columns of the other table have to be its primary key or one of its unique keys, and pair up in the order given. Both sides need the same type, which cannot be a float, a geometry or a nested type
- Leave `resource` out for a key that refers to the table itself. A table can have several foreign keys to one table. A key cannot refer to another dataset: give the columns the same [`entity`](#identifiers) instead
- `entity` says that columns can be joined. A foreign key says that `fdl commit` found every value. If only some values have a row in the other table, give both columns an `entity` and declare no foreign key, or leave the column empty in the rows without one
- Different keys of a table can be declared in different places. The same key twice is an error

The commit manifest holds them as `uniqueKeys` and `foreignKeys` of the [Table Schema](https://datapackage.org/standard/table-schema/#foreignkeys) of each table, where the source `datapackage.json` can have them too. The primary key stays in `primary_key` of the resource. Adding, changing or removing a key makes a minor version.

With `fdl:dbt`, write `unique_keys` and `foreign_keys` in `config.meta` of a model. `fdl preview` lists the other keys that dbt states: the `unique` and `foreign_key` constraints, and the built-in `unique` and `relationships` tests without conditions. Copy those that the dataset should promise. To declare all of the constraints, add `"import_constraints": true` to `fdl:dbt`. A constraint that FDL cannot use, such as one with only an `expression`, gives a warning. Tests are never declared for you, so changing a test does not change the dataset.

### Relations

`entity` on a column says what its values identify. `relations` says how two such columns of a table relate, so a reader can follow the relation without knowing the table:

```yaml
table: main.companies
columns:
  - { name: company_id, entity: example.company }
  - { name: parent_id, entity: example.company }
relations:
  - { subject: company_id, property: parentOrganization, object: parent_id }
```

It reads: in each row where both columns have a value, the company in `company_id` has the parent organization in `parent_id`. Leave a column empty in the rows where the relation does not hold.

- `subject` and `object` are columns of the same table, and both need an `entity`. Use one column per identifier. To relate things of two tables, put both identifiers in one table
- `property` is the name of the relation. FDL does not check it against a list. Prefer a term of a public vocabulary, such as [schema.org](https://schema.org/)
- Write each relation once, in one place: `relations` can be in a `*.fdl.yml` or `*.fdl.md` file, on the resource in the root `datapackage.json`, or in `config.meta` of a dbt model. The same relation twice in the list, or `relations` for one table in two places, is an error

### Documents

FDL distributes these files with the data:

- `README.md` in the dataset directory, the guide to the dataset
- the Markdown body of a `*.fdl.md` file, the guide to its schema or table
- the translations of these guides: a file beside a guide with a BCP 47 language tag before `.md`, such as `README.ja.md` or `sales.fdl.ja.md`. The tag starts with a language of two letters, so `README.old.md` is not a translation
- the files listed in `documents` of the dataset, a schema or a table. A file named `README.md` is its guide
- the `image` of the dataset
- the files in the dataset directory that these Markdown files link to, and so on

Links to hidden files or to files outside the dataset directory are errors. A linked file or a translation that Git ignores is left out with a warning unless `documents` lists it, together with the files that only it links to. If Git cannot tell, nothing is committed. `fdl check` prints every document that the next commit would distribute: look through the list before you publish.

Each document is a resource of the commit manifest. `name` is its path in the dataset directory, so a link in a Markdown document resolves against the `name` of that document and leads to the resource with the resulting name. `path` is where the content is on the host:

```json
{
  "name": "docs/sales.fdl.md",
  "path": "assets/<SHA-256 of the content>",
  "bytes": 34,
  "hash": "sha256:<SHA-256 of the content>",
  "mediatype": "text/markdown",
  "fdl:about": ["main.sales"],
  "fdl:role": "guide"
}
```

`fdl:about` lists the schemas and tables that the document describes, with an empty string for the dataset. A file that is only linked has no `fdl:about`. `fdl:role` is `guide` or `image`, and other documents have none. `fdl:links` lists the names of the documents that a Markdown document links to. A translation of a guide has no `fdl:about` or `fdl:role`: `fdl:translationOf` is the name of the guide and `fdl:language` is the language of the translation. The guide is in the dataset's `language`. A translation of a `*.fdl.md` file takes no front matter. Translations are optional, and readers show the guide where a language has none. Resources with a `path` are documents or [files that tables name](#files-that-tables-name). Tables have `fdl:files` instead.

FDL does not render documents. Readers choose how to show them, and a page that shows Markdown, HTML or SVG from a dataset has to sanitize it.

On S3, `fdl push` sends each document and the copy of the DuckLake catalog in one request with its SHA-256 as `x-amz-checksum-sha256`. The store refuses content that does not match and keeps the checksum with the object, so a server can tell that a document is what its `path` says without reading it. A document that is already there without a checksum is sent again. A document can have up to 5 GiB.

A changed document makes a minor version. Documents belong to the descriptions, so `--meta-only` commits them and `--data-only` keeps those of the latest version. Versions share the files whose content is the same.

### Files that tables name

A column with `asset: true` holds the SHA-256 of a file in lowercase hexadecimal, for example of a photo, a source document or map tiles. Leave the files in `data/assets/<SHA-256>.<extension>`. `fdl commit` reads these columns and lists each file as a resource of the manifest, like a document, with the role `asset` and the tables that name it:

```json
{
  "name": "assets/<SHA-256>",
  "path": "assets/<SHA-256>",
  "bytes": 5120,
  "hash": "sha256:<SHA-256>",
  "mediatype": "image/png",
  "fdl:about": ["main.photos"],
  "fdl:role": "asset"
}
```

A file that the previous commit lists need not be in the dataset directory, so a build that adds rows needs only its new files. If the data files of a changed table are only on the host, as when you [build on the published version](#build-on-the-published-version), `fdl commit --to HOST` reads the columns from the store of the host, which then has to hold all of them. Any other file that a row names and that is not there stops the commit. Files that no row names are left out.

These files belong to the data, as does `asset` itself: `--data-only` commits them, `--meta-only` keeps those of the latest version, and `fdl diff` shows the change of the table instead of each file. Push, publish, expire and withdraw treat them as they treat documents.

## DuckLake catalogs

A dataset built with DuckLake can be committed as it is. Point `fdl:ducklake` at the catalog database and say where DuckLake's data path is on the host:

```json
"fdl:ducklake": { "catalog": "metadata.db", "path": "tables/" }
```

`fdl commit` reads the latest snapshot of the catalog and makes one resource per table, named `<schema>.<table>`. Commit manifests list data files only in `fdl:files`; resources have no `path`. The data files are referenced where DuckLake wrote them, so they must already be on the host or in the dataset directory. `fdl push` turns DuckLake delete files into Iceberg deletion vectors in one Puffin file per table.

`fdl commit` also copies DuckLake's per-file minimum and maximum of each column into `fdl:files` as `lower` and `upper`, keyed by field ID. `fdl push` writes them to the Iceberg manifest as `lower_bounds` and `upper_bounds`, so readers such as DuckDB skip data files whose range cannot match a filter. Bounds are kept for boolean, integer, floating-point and VARCHAR columns; other columns, such as decimals, get none. A column that was a decimal of more than 18 digits before its type changed, a floating-point column with NaN in a file, and a value that does not convert exactly to the column type, get no bound, and the file is read. A zero bound of a floating-point column covers both -0.0 and 0.0. `fdl commit` also copies the null count of each top-level column into `nulls`, and `fdl push` writes it as `null_value_counts` with the file's rows as `value_counts`, so readers skip files for `IS NULL` and `IS NOT NULL`. FDL does not sort or rewrite data files: to make the bounds narrow, sort the rows when the dataset is built.

JSON columns are distributed as strings. `STRUCT`, `MAP` and list columns become Iceberg structs, maps and lists, at any depth. Integers wider than 64 bits and `UBIGINT` have no Iceberg type: cast them to `BIGINT` or `DECIMAL`. Tables with rows or deletions inlined in the catalog are refused, so write with `DATA_INLINING_ROW_LIMIT 0`. A table is also refused if a column was added to it with a default value, because readers other than DuckLake find null in files without the column: create the table again with the column, for example with `CREATE OR REPLACE TABLE`. Partition specs are not read yet; partitioned tables are written as unpartitioned Iceberg tables.

### Build on the published version

A build that only adds or replaces some rows needs the DuckLake catalog that the last build left. Each commit keeps a copy of it, which `fdl push` writes to `commits/<commit>.db`. `fdl fetch` puts it where `fdl:ducklake` names the catalog, so a fresh checkout, such as one in CI, can write on:

```sh
fdl fetch
# Build with DuckLake here.
id=$(fdl commit --to production)
fdl push "$id"
fdl publish "$id"
```

The data files stay on the host, and the build may write new ones straight there. `fdl commit --to HOST` then reads changed tables from the store of the host to check their primary keys and to make their profiles, so it needs the same `AWS_*` settings as push. The catalog gives their place relative to the dataset root, so attach it with the URL of the host's data path:

```sql
ATTACH 'ducklake:metadata.db' AS lake (DATA_PATH 's3://bucket/shop/tables/', OVERRIDE_DATA_PATH true);
```

`fdl fetch` takes the latest version unless you name another. It never overwrites a catalog. The copy on the host names the full URL of the data path, so readers can also attach it as it is: `ATTACH 'ducklake:https://data.example.org/ds/commits/<ID>.db' AS ds (READ_ONLY)`. The URL is that of the host that `fdl commit --to` names, or else of the default host. For a `file://` host, the path stays relative. The entry `fdl:ducklakeCatalog` of the manifest holds the URL as `dataPath`, and has none if the path is relative. In the fetched catalog, it is the `path` of `fdl:ducklake` again. If nothing is published yet, it says so and succeeds, and the build starts from an empty catalog. DuckDB 1.5 can open the copy of a catalog in version 1.0 of the DuckLake format, also when DuckDB 2.0 wrote to it. The copy holds the latest snapshot only, without the minimum and maximum that DuckLake keeps per table: both could hold values of rows that were removed since. DuckLake then reads the statistics of the files instead. It has no minimum and maximum of files for columns that are or were decimals of more than 18 digits, since DuckDB 1.5.0 to 1.5.4 wrote wrong ones and queries with a filter missed rows. `fdl withdraw` deletes the copy with the data of the version.

A long build can save its progress and go on in the next run. Push a commit without publishing it, and start the next run with `--pushed`:

```sh
fdl fetch --pushed
# Build the next part here.
fdl commit --to production
fdl push
# When all parts are done:
fdl publish
```

This takes the commit whose catalog was pushed last, if that catalog goes on from the one of the latest version. Otherwise, for example when another build was published in the meantime or `fdl restore` went back to an earlier version, it takes the latest version and says so. New descriptions of the same data do not get in the way. The entry `fdl:ducklakeCatalog` of a commit manifest records the pushed catalog that its own was built on as `base`. The next commit follows the fetched one, so files that were already pushed are not read again. `fdl publish` takes the last commit in the dataset directory, which is the fetched one if the last run changed nothing. To give up a commit that was not published, build with a plain `fdl fetch` and push the result. `commits/HEAD` on the host names the commit, so whoever can read the host can find it before it is published. `fdl expire` keeps the files of commits that are not published.

The copy is as public as the data, including the SQL of views and macros. If a catalog in a database other than DuckDB, an encrypted catalog, an absolute path or SQL that names a directory of your machine stands in the way, `fdl commit` warns and keeps no copy. A change of views or macros alone is not a change to commit: it goes out with the next change of tables or descriptions.

## Build on other datasets

A dataset built from other published ones can record which versions it read. Name them in the root `datapackage.json`, each with its URL:

```json
"fdl:upstreams": { "places": "https://example.com/places" }
```

Run `fdl pin` before the build. It looks up the latest version of each and prints the URL of its Iceberg catalog, one line per upstream:

```
FDL_UPSTREAM_PLACES=https://example.com/places/rest/<commit>
```

Read the upstream from that URL, so that the version recorded is the one that was read, and a version published during the build changes nothing:

```sh
export $(fdl pin)          # In GitHub Actions: fdl pin >> "$GITHUB_ENV"
dbt build
fdl commit -m "Update the tables"
```

```yaml
# profiles.yml of dbt-duckdb
attach:
  - path: places
    alias: places
    type: iceberg
    read_only: true
    options:
      ENDPOINT: "{{ env_var('FDL_UPSTREAM_PLACES') }}"
      AUTHORIZATION_TYPE: "none"
      ACCESS_DELEGATION_MODE: "none"
```

`fdl commit` copies the versions to `fdl:upstreams` of the commit manifest:

```json
"fdl:upstreams": [{
  "name": "places",
  "url": "https://example.com/places/",
  "fdl:id": "<dataset ID>",
  "fdl:version": "2.0.1",
  "fdl:commit": "<commit ID>",
  "hash": "sha256:<SHA-256 of the commit manifest>"
}]
```

With `fdl:dbt`, each table also gets `fdl:upstreams`: the upstream tables that its model reads, itself or through other models, such as `["places.search.places"]`. FDL takes them from the dbt manifest and does not parse SQL, so refer to them with `source()` and give the source the name of the upstream as its `database`:

```yaml
sources:
  - name: places
    database: places
    schema: search
    tables: [{ name: places }]
```

- `fdl commit` stops if `fdl pin` has not run for an upstream. FDL cannot tell which version a build read, only which one was pinned
- A newer version of an upstream alone is nothing to commit. It is recorded with the next change of the data or the descriptions, and by itself it makes a patch version. Adding, removing or replacing an upstream, or reading other tables of it, makes a minor version
- The upstreams belong to the data: `--meta-only` keeps those of the latest version, and `fdl restore` brings back those of the restored data
- The names and URLs are public with the manifest. A URL must not include a user, a query or a fragment
- Upstreams must be published with this CLI and readable without credentials

## Profiles

`fdl commit` summarizes each table in a JSON file, so that a page can show the table and a search index can cover its values without a query engine. The table's resource refers to the file, and push copies it to the host.

```json
"fdl:profile": { "path": "profiles/<SHA-256>.json", "bytes": 5120, "hash": "sha256:<SHA-256>" }
```

| Key | Content |
|---|---|
| `rows` | Row count |
| `columns` | `name`, `type` (the field's `fdl:type`) and statistics of each column |
| `head` | The first 10 rows, without geometry, JSON, binary and nested columns |
| `geometry` | For the first geometry column: `column`, `count`, `bbox` (`[xmin, ymin, xmax, ymax]`), `types` and `sample`, a GeoJSON FeatureCollection of up to 500 simplified shapes |

| Columns | Statistics |
|---|---|
| All but geometry | `null_count` |
| Numbers, text, dates and times | `distinct_count` and `values`, each value as text with its `count`, most common first |
| Numbers | `min`, `max`, `mean`, `std`, `q1`, `median`, `q3` and `histogram`, over the finite values |
| Dates and times | `min` and `max` as text, and `span_days` except for times |
| Booleans | `true_count` and `false_count` |

A column with at most 2,000 distinct values lists them all, and its `distinct_count` equals the length of `values`. Otherwise `values` holds the 10 most common, and `distinct_count` is an estimate in tables of more than a million rows.

A table whose data files and columns equal the previous commit's keeps its profile, and its data is not read. The kept file must be on the host that you push to or in `.fdl/profiles`, like any data file. Hidden tables get none. For a DuckLake dataset, FDL reads the data through the catalog's data path. FDL uses the DuckDB extensions `ducklake` and `spatial` and installs them on first use. A table that cannot be read is committed with a warning and without a profile, so readers must work without one; the next commit with a change tries again.

## Geometry columns

FDL publishes top-level DuckLake geometry columns and geometry columns imported with `fdl add` as Iceberg v3 geometry. For example, a reader with the DuckDB `iceberg` and `spatial` extensions loaded can use `ST_Area(shape)` directly on a geometry column named `shape`. Binary columns and geometry inside DuckLake lists, structs and maps keep their binary representation.

The commit records `"fdl:type": "geometry"`. On push, FDL reads the Parquet footers by field ID and writes the coordinate reference system (CRS) into the Iceberg schema, for example `geometry(EPSG:4612)`. Existing DuckLake data files stay unchanged. A Parquet GEOMETRY annotation without a CRS means `OGC:CRS84`, and so does a table without data files. FDL does not reproject coordinates.

Push fails if a table has data files but none has the geometry column, if a matching field lacks the GEOMETRY annotation, if the CRS has no usable authority and code, or if files disagree on the CRS. To migrate a previously published binary column, commit the DuckLake dataset again and publish the new commit. The change from binary to geometry triggers a major version bump.

## Run the MinIO integration test

Start Docker and install curl with `--aws-sigv4` (tested with curl 8.7.1). DuckDB needs the `httpfs` and `iceberg` extensions installed or available for download. Supply a local MinIO image whose entrypoint runs `minio`:

```sh
FDL_MINIO_IMAGE=fdl-minio:local cargo test --test minio -- --nocapture
```

The test launches `server /data` on a random loopback port, creates a temporary bucket, grants anonymous reads only under the test prefix and removes the container on exit. It uses fixture credentials. It checks multipart upload, reuse of a shared object, direct Iceberg reads, DuckDB reads of the latest and pinned catalogs, config cache headers and recovery, concurrent publishing and rejection of a stale ETag.

Without `FDL_MINIO_IMAGE`, the test looks for `quay.io/minio/minio:RELEASE.2025-09-07T16-13-09Z` locally. It prints a skip reason if Docker or that default image is unavailable. An explicitly selected image that fails to start fails the test.

To build the image locally with Go 1.24.8 or later and Docker:

```sh
(
  set -eu
  work=$(mktemp -d)
  cd "$work"
  export GOOS=linux GOARCH=$(docker version --format '{{.Server.Arch}}') CGO_ENABLED=0
  go mod download github.com/minio/minio@v0.0.0-20260212201848-7aac2a2c5b7c
  mkdir -p image/usr/bin image/root image/tmp image/data
  (cd "$(go env GOMODCACHE)/github.com/minio/minio@v0.0.0-20260212201848-7aac2a2c5b7c" &&
    go build -ldflags="-s -w" -o "$work/image/usr/bin/minio" .)
  tar -C image -cf - . | docker import --change 'ENTRYPOINT ["/usr/bin/minio"]' --change 'ENV HOME=/root' - fdl-minio:local
  rm -rf "$work"
)
```

## Not implemented yet

The registry ping.
