---
title: Publish to a folder or object store
description: Each step from fdl init to fdl publish, hosts on S3-compatible storage, and descriptions of tables and columns.
---

If every release in the hosted `datapackage.json` has `fdl:version`, follow the [release migration guide](/publishing/migrating-release-history) first.

Publishing takes three steps in the dataset directory:

| Step | Command | What it changes |
| --- | --- | --- |
| Make the dataset | `fdl init` | The dataset directory |
| Add files or tables | Declare files in `resources`, run `fdl add` or build in DuckLake | The dataset directory |
| Publish a version | `fdl publish -m "..."` | Freezes a commit in `.fdl/`, uploads to the host, and updates the version list |

When you want to inspect changes before publishing, or publish data and metadata separately, run `fdl commit` and `fdl push` on their own before `fdl publish`.

[Getting started](/introduction/quick-start) walks through these commands on a local folder.

## The dataset directory

Start in an empty folder. Save the [sample CSV](/introduction/quick-start) as `sales.csv` in it.

```sh
fdl init --name shop
fdl add sales.csv
```

`fdl init` writes `datapackage.json`, `README.md` and `.gitignore`. Keep the directory in version control.

`datapackage.json` is the source of the dataset: its name, its permanent ID (`id`), and its descriptions. Keep `id` as it is. The dataset ID and the qualified table name determine the UUID of each Iceberg table, and `fdl commit` stops without it. Renaming the dataset keeps the UUIDs.

`.fdl/` holds the commits made in this directory. `.gitignore` leaves it out of version control.

[Import a table](/creating/import), [include files as resources](/creating/resources) or [build tables with external tools](/creating/ducklake).

## Hosts

A host pairs a reader URL with a writable store. `fdl host add` saves it in `.fdl/config.json` for this checkout. Keep the setup commands in your build script so CI can repeat them.

```sh
fdl host add site --name local
```

The second host is optional. For S3, replace the bucket, prefix and reader URL with your own.

```sh
fdl host add s3://example-bucket/samples/shop/ --url https://data.example.org/samples/shop/ --name remote
```

Use `fdl config show` to inspect local hosts and the external DuckLake input.

- `url` is where readers get the files. A folder that you add without `--url` gets `http://localhost:8000/`, for reading it on your computer with a static HTTP server. It is written into the Iceberg metadata, so the store must be served from exactly this URL, with HTTP GET and Range requests
- `store` is where FDL writes. A relative folder is resolved from the dataset directory
- Give each dataset its own prefix
- `fdl host add` names the host `default` if you omit `--name`
- `--to` selects a host. FDL uses the only host or, with several hosts, the one named `default` if you omit `--to`

A public dataset can also be published on GitHub Pages: see [Publish on GitHub Pages](/publishing/github-pages).

### Static catalog sites and metadata export

FDL core publishes machine-readable FDL manifests and Iceberg v3 metadata without generating a root `index.html` page. To export normalized FDL metadata and documents for a separate static site or catalog generator, run `fdl export --out-dir DIR` (or `fdl export --meta-only` before data files exist).

### Publish through a gateway

For a writable Queria dataset, set `FDL_TOKEN` through your secret manager or configure a matching [credential process](/spec/credentials). Replace `acme/shop` with your account and dataset name.

```sh
fdl host add --gateway acme/shop
fdl publish -m "Add sales"
```

The default registry resolves this name to `https://data.queria.io/datasets/acme/shop/`. The same URL serves readers and accepts path-style S3 requests with the token in `x-amz-security-token`. You can select another compatible registry with `FDL_REGISTRY` or pass a full gateway URL. FDL uses `FDL_TOKEN` for writes only under the selected registry. For another URL, configure a matching `token` or `credential_process` in `credentials.toml`. Keep files local while building. The gateway does not provide AWS credentials for remote DuckLake scans.

If publishing stops, correct the reported error and run `fdl publish COMMIT_ID` with the same host and version options. Use the ID printed by the command. FDL can finish a matching reservation without listing objects. If that commit is already the latest release, the gateway receives the same version list with its current ETag to retry registration. Neither operation allocates another version. A gateway without listing or delete permissions cannot run general index reconstruction or expiration.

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

The store must support conditional PUT. FDL stops if the store rejects a conditional write as unsupported. `fdl push` and `fdl publish` require read and write permissions on the dataset prefix. Amazon S3 also needs list permission, since it answers 403 instead of 404 for a missing file without it. `fdl host repair` requires list permission, and `fdl host expire` list and delete permission.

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
- Profiles are optional. Use `fdl commit --profile` or `fdl publish --profile -m "Update"` when creating a new commit to include column statistics and sample rows. Check the samples before publication. You cannot add profiles to a frozen commit.

If pushing or publishing fails after the commit is created, FDL keeps the commit locally and prints its ID in the error. Run `fdl publish` again. If the release number was already reserved and the index update failed, run `fdl host repair` before retrying.

On SIGINT or SIGTERM (Ctrl+C or Ctrl+Break on Windows), FDL stops starting writes, waits for in-flight writes to finish, releases the lock and exits with an error. Completed writes remain in place. If a forced exit or a network failure prevents release, follow the steps below.

Local stores create `.fdl-publish.lock` at the root while writing. If a crash leaves the file behind, confirm that all writing has stopped before removing it.

On S3, run `fdl host unlock --to HOST` to inspect the owner UUID, acquisition time and origin. The origin includes the process ID and the first available value from `FDL_WRITER_ID`, `GITHUB_RUN_ID` and the OS name. Use a public job label for `FDL_WRITER_ID` since the object may be publicly readable.

Only after confirming that the process or job has stopped and no writes are in flight, run `fdl host unlock --to HOST --stopped-owner UUID`. Recovery fails if the owner differs or the lock changes during the 30-second check. A network outage or a paused process can interrupt heartbeats, so the time alone cannot establish that the writer is dead. Recovery only reads the lock and issues a conditional PUT. It requires no list or delete permissions.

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

- `fdl commit` freezes the tables and descriptions and prints the commit ID (or `nothing to commit` when unchanged). Pass `--to HOST` after `fdl host add` in a fresh checkout so the commit continues from that host's latest version
- `fdl push` uploads the data, Iceberg v3 metadata, and commit manifest without assigning a version number, so readers of the latest version do not see it yet
- If a local commit is pending, `fdl publish` retries it only when the working contents match. Differences or inspection errors stop publication. Use `fdl publish COMMIT` to select the frozen contents or run `fdl commit` first to include edits. `-m` only describes a newly created commit.
- For partial changes, run `fdl commit --data-only` or `fdl commit --meta-only`, then `fdl publish COMMIT`.

### Commit only the data or only the descriptions

Use `--data-only` in a scheduled job to update the data and keep descriptions edited elsewhere. With `--meta-only`, you can edit descriptions without the data files.

Choose one command. Each takes the part you change from the dataset directory and the other part from the latest version on the host.

```sh
fdl commit --to local --data-only
fdl commit --to local --meta-only
```

Both need a published version, so make the first commit without them. `fdl publish` refuses such a commit if the latest version on the host has changed since: make the commit again.
