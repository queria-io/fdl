---
title: Repository and distribution
---

A repository stores development history. A distribution serves tagged dataset releases. They may use the same bucket with separate write targets and read permissions. Synchronizing development history is optional.

## Example layout

```text
private/population/                      # Repository
  commits/
  refs/
public/population/                       # Distribution
  latest
  versions/1.0.0/datapackage.json
  versions/1.1.0/datapackage.json
shared/population/                       # Optional shared files
  tables/
```

This layout is illustrative. Keep private history outside the public site root. Reject identical or overlapping repository and distribution paths. When sharing is unavailable, include all necessary files with each release.

## Branches and history sync

Datasets and [registries](/spec/registry) have independent repositories. Each branch, including `main`, points to a commit within its repository. Reject merges across repositories.

`fdl clone --repository` opens `main`. By default, `fdl push` and `fdl pull` synchronize the current branch with its remote namesake. `fdl pull --branch NAME` fetches the named branch, creates or fast-forwards its local counterpart and switches to it. Refuse to switch on divergence or unsaved changes.

`fdl push` follows the parents of the current commit and transfers missing history and referenced files. Advance the remote ref conditionally after verification. Grant access only to collaborators who may read all that history, including earlier and unapproved data. Tags stay local.

`fdl pull` advances to a verified remote commit only if it descends from the local commit. Stop on divergence or concurrent updates in either direction. Exclude uncommitted changes and credentials.

## Finalizing a release

For registry publication, follow the [registry protocol](/spec/registry). The steps below apply to direct distribution to storage.

1. `fdl publish PREFIX` resolves one tag to a commit and records the initial state of `latest`. No remote repository is required.
2. Prepare [release files](/spec/) from that commit. Exclude history and working catalogs. Verify data, Iceberg metadata, profiles and other outputs before conditionally creating `versions/VERSION/datapackage.json` without overwriting an existing descriptor.
3. Update `latest` last, only if its state still matches the initial state. It contains a single path relative to the distribution root, such as `versions/1.1.0/datapackage.json`. With `--no-latest` leave the pointer untouched.

Only identical retries may reuse a version. If updating the pointer fails, the release remains available. A retry must never roll back another publisher’s update. Fail if the destination cannot enforce the required conditional writes.

Resolve `latest` once per read session. Accept only the path shape above with a valid [version name](/reference/project). Registries, [catalogs](/concepts/catalogs) and lockfiles use immutable versioned URLs. `latest` reflects the publisher’s selection regardless of version ordering. Existing dependencies stay pinned.

## Reusing files

Iceberg may reference existing Parquet files only when all conditions hold.

- Files are immutable and reads agree after applying column IDs, types, defaults and deletes.
- Readers can access the files with distribution permissions. Direct downloads reveal no restricted columns or confidential deleted rows. Apply the same disclosure checks to profiles, samples, indexes and attachments.
- Both stores protect files referenced by retained commits, releases and in-flight writes from cleanup.

Otherwise materialize permitted rows and columns in separate files and verify them. Stop publication if a safe export is impossible. Descriptor `resources[].path` still points to release-local metadata. Iceberg resolves the shared data references.

Hosts manage retention. Delete a file only after both stores stop referencing it. Publishers cannot see remote readers’ lockfiles, so explicitly retain releases needed for long-term access.
