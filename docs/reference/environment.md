---
title: Environment variables
description: Settings read by FDL and project paths and dependency URLs passed to child processes.
---

Set these in the process that runs FDL. Keep secrets out of the package and lockfile. See [credential scope](/spec/credentials).

## CLI settings

| Variable | Used for |
| --- | --- |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN` | Credentials for an `s3://` store |
| `AWS_PROFILE`, `AWS_CONFIG_FILE`, `AWS_SHARED_CREDENTIALS_FILE` | AWS configuration used when `AWS_ACCESS_KEY_ID` is not set |
| `AWS_REGION` | Region of the store (`auto` for Cloudflare R2) |
| `AWS_ENDPOINT_URL` | S3 API endpoint of a provider other than Amazon S3, without the bucket or prefix |
| `FDL_AUTHOR_NAME`, `FDL_AUTHOR_EMAIL` | Author recorded in a commit. The name falls back to Git's `user.name`; the email is recorded only when set |
| `FDL_REGISTRY` | Base URL for `OWNER/DATASET`. Defaults to Queria. Overridden by `--registry`. Direct URLs and saved dependencies ignore it. |
| `FDL_TOKEN` | Bearer token sent only to the host named by `--from` or `fdl mirror` (never to dependencies) |
| `FDL_DEP_<NAME>_TOKEN` | Bearer token for a specific dependency named `<name>` (uppercase) |
| `FDL_CREDENTIALS_FILE` | Path to the HTTP credentials file (default `~/.config/fdl/credentials.toml`, permissions `0600` on Unix) |
| `FDL_WRITER_ID` | Identifies the writer in lock diagnostics. Defaults to the run ID prefixed with `run-` when `GITHUB_RUN_ID` is present, otherwise the platform name. |
| `FDL_SCAN_MEMORY_MIB` | DuckDB memory budget for scans, in MiB. Use a decimal integer of at least 128 with at most nine digits. |
| `FDL_SCAN_TEMP_DIR` | Existing parent directory for temporary copies during remote DuckLake scans on an S3 host. |

## Variables passed by fdl run

| Variable | Value passed to the child |
| --- | --- |
| `FDL_WORKING` | Absolute DuckLake catalog path (default `.fdl/metadata.db`) |
| `FDL_DATA_PATH` | Absolute data directory ending in `/` (default `tables/`) |
| `FDL_DEP_<NAME>` | `<url>rest/<commit>`. A package without tables may have no catalog. |
| `FDL_DEP_<NAME>_MANIFEST` | `<url>datapackage-<commit>.json` |
| `FDL_DEP_<NAME>_VERSION` | Locked version |

`fdl config ducklake` overrides the defaults. FDL creates directories and leaves catalog creation to the child. `<NAME>` is the uppercase dependency alias. FDL clears inherited `FDL_DEP_*` values except explicit `FDL_DEP_<NAME>_TOKEN` variables. Run trusted commands only, as they inherit the rest of your environment. FDL leaves the credential store untouched. [Build examples](/using/install)

A format 1 lock preserves its historical manifest path. Format 2 derives the current path offline. For an older `commits/<id>.json` descriptor, read the exact path from the version list with `fdl url VERSION --from URL`.
