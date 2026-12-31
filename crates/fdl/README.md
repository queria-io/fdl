# fdl (CLI 0.51)

The FDL CLI is written in Rust. It publishes versioned datasets as static [Data Package 2.0](https://datapackage.org/) manifests paired with [Apache Iceberg](https://iceberg.apache.org/) v3 metadata and Parquet data files from any static host: a folder, GitHub Pages, or S3-compatible object storage.

## Install

With [uv](https://docs.astral.sh/uv/), on Linux (glibc 2.35 or later) and macOS, x86_64 and ARM, and on Windows, x86_64:

FDL 0.51.0 ships the Rust binary only. Pin `fdl-cli==0.50.2` if you import the Python module or use the previous CLI commands.

```sh
uv tool install 'fdl-cli==0.51.0'
fdl --version
```

Each [release](https://github.com/queria-io/fdl/releases) whose tag starts with `cli-v` also has the binaries as archives, with their hashes in `SHA256SUMS`.

To make a release, set the version in `Cargo.toml`, merge the change, then push the tag `cli-v<version>`.

## Commands

| Command | Role |
| --- | --- |
| `fdl init [--name NAME]` | Create `datapackage.json`, `README.md`, and `.gitignore` |
| `fdl table add FILE [--name [SCHEMA.]TABLE] [--type COLUMN=TYPE]... [--encoding ENCODING]` | Import a CSV, JSON, or Parquet file as a qualified `<schema>.<table>` table (supports nested `STRUCT`/`LIST`/`MAP` and `JSON` columns, assigns stable field IDs, and extracts Parquet footer statistics) |
| `fdl table remove TABLE` | Take a table out of the next commit. Published versions keep it |
| `fdl host add [STORE] [--url URL] [--name NAME]` | Add a place to publish the dataset to: a folder or `s3://` address |
| `fdl host list` | List the hosts with their URLs and stores |
| `fdl check` | Validate identifiers, descriptions, and table references, and show documents, titles, column counts, guides, and keys |
| `fdl status [--to HOST]` | Show what is not committed, pushed, or published yet |
| `fdl export [--from URL \| --to HOST] [VERSION] [--meta-only] [-o FILE \| --out-dir DIR]` | Export normalized Data Package 2.0 metadata (or a `datapackage.json` + `assets/<sha256>` bundle) standalone |
| `fdl dep add NAME URL [--version RANGE] [--definitions]` | Declare a SemVer dataset dependency (or `--definitions` entry) in `datapackage.json` and lock it in `fdl-lock.json` |
| `fdl dep remove NAME [--definitions]` | Remove a dependency or definition from `datapackage.json` and `fdl-lock.json` |
| `fdl dep list` | List declared dependencies and definitions with ranges and locked versions |
| `fdl lock [--verify]` | Resolve unlocked or changed entries into `fdl-lock.json`, or verify locked hashes online |
| `fdl update [NAME...]` | Update locked versions to the newest active version matching their SemVer range |
| `fdl env` | Print `FDL_DEP_<NAME>`, `FDL_DEP_<NAME>_MANIFEST`, and `FDL_DEP_<NAME>_VERSION` from `fdl-lock.json` |
| `fdl run -- COMMAND [ARGS...]` | Run a command with locked `FDL_DEP_<NAME>*` variables injected |
| `fdl commit [--data-only \| --meta-only] [--to HOST] [-m MESSAGE]` | Freeze the dataset, or one part of it, into an immutable commit |
| `fdl ducklake fetch [--to HOST] [--pushed \| VERSION]` | Fetch the DuckLake catalog of a published version, or of the last pushed commit, to build on it |
| `fdl push [--to HOST] [COMMIT]` | Copy a commit to a host and write its Iceberg v3 metadata and static REST catalog |
| `fdl publish [--to HOST] [-m MESSAGE] [--data-only \| --meta-only] [--minor \| --major] [COMMIT]` | Commit changes if needed, push to a host, give the commit a SemVer version, and make it the latest |
| `fdl serve [--to HOST]` | Serve the local folder of a host at its URL on this computer |
| `fdl log [--to HOST \| --from URL]` | List the published versions, the newest first |
| `fdl url [--to HOST \| --from URL] [--sql] [VERSION]` | Print where to read a version, or the SQL that reads it with DuckDB |
| `fdl diff [--to HOST \| --from URL] OLD NEW` | Show what changed between two versions or commits |
| `fdl restore [--to HOST] [--data-only] VERSION -m REASON` | Commit the content of an earlier version again |
| `fdl repair [--to HOST]` | Rebuild a lost or damaged version list (`datapackage.json`) from `releases/` records |
| `fdl expire [--to HOST] VERSION... [--yes] [--resume]` | Delete the data, Iceberg metadata, profiles, unreferenced assets, and commit manifests of retired versions |

Run the commands in the dataset directory. To run them from elsewhere, as in scripts, pass `-C DIR` before the command, as with `git -C`.

## Try it

```sh
cargo build
export PATH="$PWD/target/debug:$PATH"
mkdir shop && cd shop
fdl init
fdl table add ../sales.csv
```

Add a host. Without an argument, FDL publishes to the folder `site` in the dataset directory. Then publish:

```sh
fdl host add
fdl publish -m "Update the tables"
fdl serve
```

The version list is at `http://localhost:8000/datapackage.json`, and each commit manifest sits at `http://localhost:8000/datapackage-<commit>.json`. `fdl url --sql` prints the SQL that reads it with DuckDB:

```console
$ fdl url --sql
ATTACH 'x' AS "shop" (TYPE iceberg, ENDPOINT 'http://localhost:8000/rest', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
```

## Publication hosts

`fdl host add STORE --url URL` writes `fdl:publish` in the source `datapackage.json`. A folder without `--url` gets `http://localhost:8000/`, for `fdl serve`, and is added to `.gitignore` if it is in the dataset directory. Each host has a reader URL and a writable store. A relative folder is resolved from the source package directory.

```json
"fdl:publish": {
  "local": { "url": "http://localhost:8000/", "store": "site" },
  "remote": {
    "url": "https://data.example.org/samples/shop/",
    "store": "s3://example-bucket/samples/shop/"
  }
}
```

The reader URL must serve the same files and support HTTP GET, Range requests, and CORS (for browser readers). It is embedded in the Iceberg metadata. Give each dataset its own prefix. Use `--to` to select a host. With no selection, FDL uses the only host or the one named `default`.

FDL core does not generate a human-facing `index.html` page at the host root. Use `fdl export --out-dir DIR` to export normalized Data Package 2.0 metadata and documents for separate static catalog or documentation site generators.

### S3-compatible storage

Create the bucket first. Supply `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and `AWS_REGION` in the process environment. Set `AWS_SESSION_TOKEN` for temporary credentials. Without `AWS_ACCESS_KEY_ID`, FDL reads the AWS configuration (`~/.aws/config`, `~/.aws/credentials`, `AWS_PROFILE`), and renews temporary credentials from it before they expire. A push that takes longer than the credentials last needs this: name a command that prints new ones as `credential_process` in the configuration. Leave `AWS_ENDPOINT_URL` unset for standard S3. For another provider, set it to the S3 API endpoint without the bucket or prefix. For example, R2 uses `https://<account-id>.r2.cloudflarestorage.com` and region `auto`. Keep credentials and API endpoints out of the package.

```sh
fdl publish --to remote
```

`fdl publish` pushes the commit first if the host does not have it. `fdl push` copies a commit without giving it a version. Both commands accept a commit ID after the host selection.

**Required store permissions**:
- `fdl push` and `fdl publish` require **read and write** access on the dataset prefix. They do not list files, but Amazon S3 answers 403 instead of 404 for a missing file without list access.
- `fdl repair` requires read, write, and list access.
- `fdl expire` requires read, write, list, and delete access.

Large files are written with multipart uploads. Conditional PUT support is required. FDL stops if the store rejects a conditional write as unsupported. When the connection to the store breaks or the store is busy, FDL retries up to five times. `fdl status` does not wait.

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
          gh release download cli-v0.51.0 -R queria-io/fdl -p fdl-x86_64-unknown-linux-gnu.tar.gz -p SHA256SUMS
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
          fdl table add sales.csv
          fdl publish --to pages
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

- The branch keeps a single commit, since FDL has its own versions. Files deleted by `fdl expire` therefore leave the branch too. GitHub can still serve an old commit to those who know its ID: ask GitHub Support to remove data that must not stay public
- [GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits) serves sites of up to 1 GB, with a soft limit of 100 GB of traffic a month, and Git on GitHub takes files of up to 100 MB. Delete old versions with `fdl expire`, or publish larger datasets to S3-compatible storage
- Pages lets readers cache every file for 10 minutes, so a new version can take that long to appear
- If the columns of the file change, run `fdl table add` in your own checkout too and commit `datapackage.json`: it holds the IDs of the columns
- Pages allows CORS and Range requests, which readers in a browser need

### Integrity and concurrent publishing

`fdl commit` records the SHA-256 hash of every data file and delete file as `hash` in `fdl:files`. A file of the previous commit keeps its hash. A DuckLake data file that is new and only on the host is read there by `fdl commit --to HOST`.

Push checks existing data against these hashes. It writes data first, then Iceberg v3 metadata, the static REST catalog, and finally the immutable commit manifest at `datapackage-<ID>.json` at the host root (`Cache-Control: max-age=31536000, immutable`). Because the manifest sits at the host root, Data Package 2.0 relative paths (`tables/...`, `assets/...`) resolve directly without parent traversal. Readers locate manifests by following `path` in `datapackage.json`, preserving compatibility with earlier preview hosts whose manifests sit at `commits/<ID>.json`.

Publish verifies the hosted manifest's SHA-256 against the local commit, checks that every referenced file, profile, document, DuckLake catalog, Iceberg file, and REST file exists at its recorded size, and conditionally updates `datapackage.json` (`Cache-Control: no-cache`) using `If-Match` / `.fdl-publish.lock`.

### Repair the version list

Every publication is recorded in `releases/<version>.json`, and every expiration is recorded in `releases/<version>.expired.json`. If `datapackage.json` is lost or damaged, rebuild it from `releases/`:

```sh
fdl repair
```

`fdl push`, `fdl publish`, and `fdl expire` verify `datapackage.json` against `releases/` before writing (only `fdl expire` lists files for it) so no version number is ever reused and no file of a lost version is deleted.

### Retiring versions (`fdl expire`)

Use `fdl expire` to reclaim storage or delete mistakenly published versions. First publish a clean version if the latest version holds bad data, because the latest version cannot expire:

```sh
fdl expire 1.2.0 1.2.1
fdl expire 1.2.0 1.2.1 --yes
```

`fdl expire` prints what it would delete until you add `--yes`. It deletes the version's Iceberg/REST metadata, its commit manifest (`datapackage-<ID>.json` or legacy `commits/<ID>.json`, deleted last so `--resume` is crash-safe), and any data files, profiles, assets, and DuckLake catalog not referenced by any remaining active version or unpublished pushed commit. It removes `hash` and `fdl:catalog` from the entry in `datapackage.json` and records `fdl:expired`, keeping the version number retired so it is never reused. Legacy entries marked `fdl:withdrawn` on older hosts remain unreadable and are skipped by version resolution.

### Read with Iceberg readers

`fdl url --sql` prints the DuckDB `ATTACH` statement for a dataset (using `--from URL` for any remote host, authenticated via `FDL_TOKEN` or `~/.config/fdl/credentials.toml`). For authenticated hosts, `fdl url --sql` also prints a `CREATE SECRET` statement for the whole host, with a placeholder (`<FDL_TOKEN>`, or `<header name>` for custom headers) rather than exposing raw secrets on stdout.

Other Iceberg readers use the static REST catalog at `<url>/rest`, or `<url>/rest/<commit>` for one version. The manifest `datapackage-<commit>.json` describes the version. A table has `resources[].path` when it has no delete files and every Parquet file matches `schema.fields`, for Data Package tools such as Frictionless. `fdl:files` is a record for the commands of `fdl`: readers must not depend on it.

### Dependencies, lockfile, and HTTP credentials

Declare upstream datasets in `datapackage.json` under `fdl:dependencies` (or `fdl:definitions` for entity identifiers) with SemVer ranges:

```sh
fdl dep add places https://data.example.org/places/ --version "^1.0.0"
fdl lock --verify
fdl update
fdl env
fdl run -- dbt build
```

`fdl-lock.json` is committed to Git alongside `datapackage.json`. `fdl env` and `fdl run` work offline and expose `FDL_DEP_<NAME>` (when the upstream publishes Iceberg REST metadata), `FDL_DEP_<NAME>_MANIFEST`, and `FDL_DEP_<NAME>_VERSION`.

Private HTTP hosts authenticate via:
1. `FDL_DEP_<NAME>_TOKEN` (for a named dependency or definition)
2. `FDL_TOKEN` (only for `--from URL`, never forwarded to dependencies)
3. `~/.config/fdl/credentials.toml` (or `FDL_CREDENTIALS_FILE`, permissions `0600` on Unix), supporting `token`, `headers`, and `credential_process` matched by exact origin and `/` path boundary.

Credentials are never sent over plain `http://` (except `localhost` / `127.0.0.1` / `[::1]`) and never forwarded across host or path-prefix redirects.

### Describe a dataset and export standalone metadata

FDL validates source descriptions, manifests, catalogs, and lockfiles against bundled v2 JSON Schemas in [`schemas/v2/`](schemas/v2/):

- `https://fdl.queria.io/schemas/v2/dataset.json` (source `datapackage.json`, using `id` and `keywords`; legacy `fdl:id` and `topics` aliases are accepted unless duplicated)
- `https://fdl.queria.io/schemas/v2/schema.json` (`*.fdl.yml` / `*.fdl.md`)
- `https://fdl.queria.io/schemas/v2/table.json` (`*.fdl.yml` / `*.fdl.md`, qualified `table: <schema>.<table>`)
- `https://fdl.queria.io/schemas/v2/manifest.json` (`datapackage-<commit>.json`)
- `https://fdl.queria.io/schemas/v2/catalog.json` (`datapackage.json`)
- `https://fdl.queria.io/schemas/v2/lock.json` (`fdl-lock.json`)

Use `fdl export` to output normalized Data Package 2.0 JSON standalone:

```sh
fdl export --meta-only                  # stdout without local data files
fdl export --out-dir ./bundle           # datapackage.json + assets/<sha256>
fdl export --from https://data.example.org/shop/ -o shop.json
```

## DuckLake catalogs, bounds, profiles, and geometry

- Point `fdl:ducklake` at `metadata.db` and `tables/` to commit DuckLake tables directly (`DATA_INLINING_ROW_LIMIT 0`). Use `fdl ducklake fetch [--pushed]` to continue incremental builds.
- `fdl commit` records canonical per-file `lower`/`upper` bounds (`boolean`, `int`/`long`, `float`/`double`, `decimal`, `string`, `date`, `time`, `timestamp`, `timestamptz` in 6-digit microsecond / UTC `Z` form) and top-level `nulls` for both DuckLake and `fdl table add` tables, and writes them to Iceberg v3 manifests.
- Top-level geometry columns from `fdl table add` and DuckLake are published as Iceberg v3 geometry with their Parquet CRS (default `OGC:CRS84`).
- Visible tables get a summary profile at `profiles/<sha256>.json` (`rows`, `columns`, `head`, and `geometry` sample).

## Run the MinIO integration test

Start Docker and install curl with `--aws-sigv4` (tested with curl 8.7.1). DuckDB needs the `httpfs` and `iceberg` extensions installed or available for download. Supply a local MinIO image whose entrypoint runs `minio`:

```sh
FDL_MINIO_IMAGE=fdl-minio:local cargo test --test minio -- --nocapture
```

Without `FDL_MINIO_IMAGE`, the test looks for `quay.io/minio/minio:RELEASE.2025-09-07T16-13-09Z` locally. It prints a skip reason if Docker or that default image is unavailable. An explicitly selected image that fails to start fails the test.
