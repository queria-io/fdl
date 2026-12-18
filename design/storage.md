# Repository and Distribution

[日本語](storage.ja.md) · [Build](build.md) · [Storage contract](../docs/spec/storage.md)

## Development history

A Repository stores private commits and references. Distribution exposes selected releases. They may share a bucket if access policies isolate both namespaces. Reserve distinct, non-overlapping prefixes. Reject overlapping roots and paths that cross into the sibling namespace, including normalized aliases. A public bucket that exposes history cannot host the private repository.

A repository clone sets the default remote. If unset, remember the first explicit remote after a successful push or pull. Require an explicit destination until then. Tags stay local. Source files are managed separately.

- `fdl push [REMOTE]` pins the current commit, transfers missing ancestors and referenced objects, then advances the matching private remote branch conditionally. Never upload the live DuckLake catalog, credentials or uncommitted edits. Reject divergence. A review must identify a specific commit.
- `fdl clone --repository REMOTE DIRECTORY` checks out `main` from verified history. `fdl pull [REMOTE]` requires a clean workspace and a fast-forward. Validate before switching local state. A consumer's `fdl clone DESCRIPTOR DIRECTORY` installs a release in a new project without granting access to development history.

## Branches

In both dataset and [registry](federation.md) repositories, `fdl branch NAME` creates a branch at the current commit and switches to it. `fdl switch NAME` selects an existing branch. Refuse switching or merging with uncommitted edits. By default push and pull synchronize only the current branch with its remote namesake. Create new references only if absent and fast-forward existing references only.

Branch names match `^[A-Za-z0-9][A-Za-z0-9_-]*$`. On another machine, `fdl pull [REMOTE] --branch NAME` verifies the requested remote branch, creates or fast-forwards its local namesake and switches to it. Leave all other branch references intact. With uncommitted edits or divergence, refuse without moving any reference or switching branches.

`fdl merge NAME` merges the named branch into the current branch. Fast-forward where possible and do nothing if already integrated. For divergent histories:

- Refuse a dataset merge.
- For registries compare the common ancestor and both tips per dataset. Accept one-sided changes. If both sides changed a dataset, require identical listing metadata and pinned references. Even distinct new versions of the same dataset conflict.
- Revalidate publisher identities and destinations. Regenerate listings and hashes from merged records instead of merging generated JSON. After validation conditionally advance the current reference to a two-parent commit. Stop on conflicts or concurrent updates without overwriting existing references.

## Direct distribution

These steps apply to `fdl publish PREFIX [--tag VERSION] [--no-latest]`. [Registry publication](federation.md) follows the same rules for object reuse and reclamation.

1. Resolve the local tag once. No remote repository is necessary. Record the observed generation of `PREFIX/latest` before publication, including absence. Persist that precondition with the target and operation identity across retries.
2. Stage files from the selected commit only. Adjust paths and hashes, set the descriptor's `version` to the tag and verify the complete release. Do not run scripts. Write `PREFIX/versions/VERSION/datapackage.json` last within the version using create-only semantics. Accept an identical retry and reject conflicting bytes.
3. Unless `--no-latest` was selected for a historical release, conditionally replace `latest` with the relative path `versions/VERSION/datapackage.json`. Use compare-and-swap or an equivalent locked local transaction. If already pointing there, succeed. On conflict retain the release, report the failed switch and never retry against a newer generation. Without a saved precondition, an existing release alone cannot authorize moving the pointer. Do not update access controls or registry records.

## Shared objects and reclamation

Verify immutability, digest, reader compatibility and retention before reusing Parquet or attachments. Compare the bytes available to a direct reader with the release permissions. Check excluded columns, deleted rows, statistics, samples and metadata paths. A delete vector or projection cannot hide bytes from a file download. If sharing is unsafe, materialize the authorized snapshot in isolated storage and validate it again. Fail closed if the result cannot be verified.

Protect references from both namespaces during writes, reads, compaction and cleanup. Trace all retained commits, tags, releases, managed dependency pins and active operations through Iceberg metadata, manifests, delete files and attachments. An external lockfile alone cannot guarantee retention. Delete only after a grace period and a second reachability check under a reclamation lock shared with writers. Stop collection on incomplete inventories. If the stores cannot coordinate retention, keep independent copies.

## Dependency updates

Keep [lockfile](../docs/spec/lock.md) tracking per alias. Two aliases pointing at the same release may have different update policies.

1. Select every entry in `tracking` for `fdl update` or just the named entry for `fdl update ALIAS`. Reject unknown aliases. Skip pins. If nothing qualifies, succeed without network requests or writes.
2. Fetch each stored listing URL once, regardless of registry configuration changes. Match the locked publisher ID and dataset name. Require one active default. Never infer it from version ordering.
3. Require an alias with `--from`. Resolve the new source as for installation. Record the listing URL for an unversioned registry reference. Remove the alias from `tracking` for an exact version, URL or path. Apply this change even if the resolved release stays the same.
4. Repoint only selected roots. Preserve shared nodes and follow each release’s exact transitive pins. Replace the lock atomically after verifying the entire graph and hashes. A missing default or failed check leaves the original bytes intact.

## Pending acceptance cases

| ID | Operation | Expected result |
| --- | --- | --- |
| S01 | Push two commits, publish only the first by tag. | Private history contains both. Public readers can read only the first release. |
| S02 | Pull with edits or a divergent history. | Preserve the local reference and edits. |
| S03 | Race two releases and retry the losing pointer update. | Both descriptors remain readable and the winner stays current. |
| S04 | Share an unchanged file, then compact the repository. | The retained release still reads identical rows. |
| S05 | Publish a projection with deleted rows and inspect raw files. | No excluded values or private references are retrievable. |
| S06 | Publish locally with no remote and backfill with `--no-latest`. | The historical version resolves directly and the pointer stays unchanged. |
| S07 | Create and push a branch, then clone the repository elsewhere. | Clone selects main. Pushing the proposal leaves main unchanged. |
| S08 | Merge divergent dataset history. | Reject without moving either branch. |
| S09 | Merge changes to distinct datasets in a registry. | Both survive with valid hashes up to the root. |
| S10 | Change the same dataset on both sides. | Identical changes merge. Different changes leave references intact. |
| S11 | Pull a named proposal on a second machine. | Switch to the local namesake without moving main. Invalid names and divergent histories leave checkout unchanged. |
| S12 | Start [the guide](../docs/guides/dependencies.md) with monthly and daily sharing one release. Change both defaults and test each command independently. | Bulk updates daily and coffee_costs. Targeting daily updates only daily. The monthly version and hash stay intact. |
| S13 | Update pinned monthly, then an unknown alias. | Skip the pin successfully. Reject the unknown alias. Neither requests nor writes occur. |
| S14 | Fail publisher ID or hash validation for the second bulk update. | Preserve the original lock including the first dependency. |
| S15 | Use `--from` to follow the default and then pin again without changing the resolved version. | The alias becomes eligible and then ineligible. Other aliases stay unchanged. |
