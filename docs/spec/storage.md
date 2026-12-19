---
title: Repository and distribution
---

A repository stores development history. A distribution serves dataset releases. You can publish a local commit without syncing its history.

## Example layout

This example adds a private repository to the [release distribution guide](/guides/share). Run these commands in `places/` with the current commit tagged `1.0.0`.

```sh
fdl push ../private/places
fdl publish ../releases/places --tag 1.0.0
```

`push` sends the history of the current branch. `publish` writes only the release files from the tagged commit.

```text
../private/places/                 # Repository
  commits/
  refs/
../releases/places/                # Distribution
  latest
  versions/1.0.0/
    datapackage.json
    profiles/  # When profiles are included
    tables/
```

Use separate permissions even within one bucket. Reject paths that coincide or nest after normalization. Keep repositories out of buckets that grant public access to all objects.

## Branches and history sync

Datasets and [registries](/spec/registry) have independent repositories. Each branch points to a commit within its repository. Reject merges across repositories.

`fdl clone --repository REMOTE DIRECTORY` verifies the history, opens `main` and saves the source as the default remote. If a local project has no default remote, specify `REMOTE` on the first `push` or `pull`. FDL saves it on success.

| Command | Branch updated |
| --- | --- |
| `fdl push [REMOTE]` | Remote branch matching the current branch |
| `fdl pull [REMOTE]` | Current local branch, from the matching remote branch |
| `fdl pull [REMOTE] --branch NAME` | Create or update local `NAME` and switch to it. Leave other branches unchanged. |

`push` follows the parents of the commit selected at startup and transfers missing history and referenced files. Grant access only to collaborators who may read all that history, including earlier and unapproved data. Exclude local tags, the working DuckLake catalog, unsaved changes and credentials. Manage CSV inputs and SQL separately.

Verify the transfer before updating a branch ref. Create a ref only if absent and allow only fast-forward updates to existing refs. Leave refs and the current branch unchanged on divergence, concurrent updates or unsaved changes during a pull.

To use a published release, run `fdl clone DESCRIPTOR DIRECTORY` to install it in a new project. Readers need no access to development history. Use [`fdl update`](/guides/dependencies) to update dependencies.

## Finalizing a release

These steps apply to direct storage publication with `fdl publish PREFIX [--tag VERSION] [--no-latest]`. Permissions and registry listings stay unchanged. `fdl publish HANDLE/NAME` follows the [registry protocol](/spec/registry).

1. Resolve the local tag to a commit once. Omit `--tag` only when the current commit has exactly one tag. For updates to `latest`, save its initial generation or absence with the target and operation ID.
2. Adapt [release file](/spec/) references and hashes to the destination and set `version` to the tag name. Do not rerun scripts. Verify data, Iceberg metadata, profiles and other outputs before creating `PREFIX/versions/VERSION/datapackage.json` last. Accept retries only for identical content.
3. Update `PREFIX/latest` only if the initial condition still holds. Require conditional writes or an equivalent local lock. Skip this step with `--no-latest`.

In the example above, `../releases/places/latest` contains one line.

```text
versions/1.0.0/datapackage.json
```

An identical pointer counts as success. On conflict, retain the release and report the failed switch. Reuse the original condition on retries. If it cannot be recovered, leave `latest` unchanged when resending an existing release.

Resolve `latest` once per read session. Accept only a relative path in the form above with a valid [version name](/reference/project). Version ordering plays no role. Registries, [catalogs](/concepts/catalogs) and lockfiles use immutable versioned URLs.

## Reusing files

Share Parquet files or attachments across stores only when all conditions hold.

- Files are immutable, hashes match and distribution permissions allow access. Parquet reads agree after applying column IDs, types, defaults and deletes.
- Direct downloads reveal no restricted columns or confidential deleted rows. Check profiles, samples, indexes, attachments and paths in metadata as well.
- Both stores protect referenced files during cleanup and compaction.

Descriptor `resources[].path` points to release-local metadata. Iceberg resolves shared data references. If sharing is unsafe, write permitted content to separate files and verify them. Stop publication if safety cannot be verified.

## File cleanup

Trace references from retained commits, tags, releases, managed dependencies and active operations. Include Iceberg metadata, manifests, data files, delete files and attachments. Publishers cannot see external readers’ lockfiles, so explicitly retain releases needed for long-term access.

After a grace period, acquire the same lock as writers and recheck both stores. Delete only unreferenced files. Stop cleanup if references cannot be enumerated.
