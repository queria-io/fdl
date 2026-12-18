# Registry publication and catalog harvesting

[日本語](federation.ja.md) · [Registry protocol](../docs/spec/registry.md) · [Release format](../docs/spec/index.md)

Each dataset repository owns one dataset. A separate private FDL repository manages the registry. The registry generates its catalog from published releases. Every listed dataset must open as a static database.

## Parsing identifiers

The CLI and DuckDB extension use the same classification rules. First recognize URLs supported by the operation, absolute paths and relative paths starting with `./` or `../` (including Windows separators). Never parse `@` inside these sources as a version separator. Do not probe the filesystem to choose a kind or retry another kind after resolution fails.

Registry references take the form `handle/dataset` or `handle/dataset@version`. Validate the handle, name and tag separately. Reject a leading `@`, empty components and repeated separators before network access or writes. `fdl publish` takes an unversioned identifier and selects a local tag. The per-handle CLI configuration key is `handle:registry`. These rules do not apply to repository-only arguments or file paths inside descriptors.

## Shared read path

Static registries and queria.io generate two listings using the Data Package 2.0 [Data Catalog recipe](https://datapackage.org/recipes/data-catalog/) with `profile: data-package-catalog`. Both are absent before first publication.

Each resource carries a unique local alias `name`, `profile: data-package`, `format: json`, `path` and `hash`. Compute `hash` as `sha256:` followed by the SHA-256 digest of the referenced JSON bytes. Verify before reserialization.

### Dataset listing

Use `GET /datapackage.json` for browsing and harvesting only. By default the root points directly to each dataset’s version listing, for example `example/coffee_shop/datapackage.json`. Both this reference and individual releases also carry `fdl:handle`, `fdl:name` and the permanent publisher URL `fdl:publisher`.

Optionally split the catalog into same-origin child catalogs. A child reference uses only the five common fields. All three identity fields must be absent to identify a child. Reject partial identities. Normalize target URLs to detect cycles and duplicates. Reject duplicate datasets across branches.

### Version lookup

1. Resolve names directly with `GET /HANDLE/NAME/datapackage.json`, skipping the root. Each entry identifies one release. Verify the handle, dataset name, publisher identity and origin.
2. Match `fdl:version` exactly. Where unversioned lookup is supported, require exactly one active entry with `fdl:default` set to true. Reject any selected entry with `fdl:withdrawn` set to true. Both flags are optional booleans.
3. Validate `hash` and the immutable `path` (for example `versions/1.0.0/datapackage.json`) before fetching the release descriptor. Verify its exact bytes against the digest and check its name and version. Direct immutable URLs and locked references bypass both listings.

## Publication

Pin a local tag using the [build rules](build.md). Verify the dataset name. Stage only the tagged release with its version, excluding history and scripts. Apply the [file reuse rules](storage.md). Verify the Iceberg metadata and data files before exposing the release. Identical retries succeed. Reject conflicting content and version reuse after withdrawal.

A registry commit records listing metadata and pinned release references. Reserve one permanent publisher ID per handle before creating proposals. Serialize first allocation in the authoritative registry and distribute that mapping to working copies before concurrent submissions. Never mint independent IDs on proposal branches. Retain the referenced objects independently of dataset history and tags. Keep pending objects and references private even if their URLs are guessed.

### Register an already public release by URL

The publisher submits one release descriptor through queria.io. Verify publishing rights and control of the hosting origin. Accept fixed URLs only on approved public HTTPS origins. Validate downstream references without forwarding registry credentials. Check the release name, version, descriptor digest and readability of each table.

Use the normal listing workflow, recording the external URL as `path` and its verified digest as `hash` in the version list. This neither mirrors the data nor harvests a registry. Review covers the listing. The host retains the already public files. Revalidate before listing and reject replacement of an existing version.

### Branch protection and review

FDL creates branches, merges changes and detects conflicting ref updates. A fast-forward check cannot establish permission or approval. Keep protection rules and approval records out of the distributed `datapackage.json`.

- An individual can update `main`, export locally and deploy the result.
- A municipality allows editors to update their own proposal refs and create new objects. Deny replacement or deletion of existing objects, writes to `main` and writes to public storage. If storage cannot isolate those permissions, keep shared storage read-only for editors and have an administrator import proposals from a separate private location.
- On queria.io the service checks permissions and approvals under the organization’s policy.

For manual review, an administrator updates `main`. To enforce approval, only the service or a trusted integration job may write shared `main`. Match the repository, target branch and proposed commit ID against the approval record. Stop on missing approval or a mismatch. Deploy only from shared `main` and keep deployment credentials away from proposal code.

### Hosted submission

`fdl publish HANDLE/NAME [--tag VERSION] [--registry URL]` submits to the configured service (default `queria.io`). The service checks publisher authorization and either conditionally advances `main` or commits to a private proposal branch according to policy. When review is required return `pending` and the registry commit ID. Search results and public files stay unchanged. Operators enforce branch protection and approval outside FDL. Review a specific commit ID and repeat review if it changes.

### Static registry

1. The operator runs `fdl init NAME --registry URL` to create a private repository with a public origin and an empty initial commit on `main`. Use [branches](storage.md) to isolate proposals.
2. From the dataset run `fdl publish HANDLE/NAME --tag VERSION --repository DIR`. DIR is the local registry working copy. Automatically commit to its current branch without transferring or deploying anything remotely. Reject simultaneous use of `--registry`.
3. The operator or a trusted deployment job verifies the latest commit on `main`. Run `fdl export --registry --output DIR` in the registry to generate distribution files in a dedicated empty directory. Deploy separately.

### Delivery and recovery

Both modes serve only the latest operator-authorized `main`. Exclude proposals and history. Generate releases first, then version listings and parent catalogs, updating the root last. Recompute ancestor digests on additions and withdrawals. Preserve identity, path and digest when setting `fdl:withdrawn` to true.

Serialize deployments per registry. Recheck the `main` ID and destination generation immediately before a conditional switch. Abort stale jobs and restart from current state on generation conflicts. Keep incomplete output private and retain the previous deployment until success. Apply the same visibility rules to search.

Dataset `fdl push` transfers development history. `fdl publish PREFIX` writes directly to storage. Neither updates the registry. [Preview and site export](catalog.md) show one dataset.

## Harvesting

Poll only administrator-approved FDL registries. Match identities across listings and verify public releases via the shared read path. Check readability and restrict every request and redirect to approved public destinations. Never forward credentials. Reject changes to immutable identities.

Index results by origin, publisher ID, name and version. Link to the original registry for installation. Keep imported entries out of the local release namespace and generated listing to prevent recursive harvesting.

Serialize polls per source.

1. Fetch the root on every poll. On first sync traverse every branch, verifying each referenced JSON file against its parent digest.
2. On later polls reuse a verified subtree only when the same entry in the same parent has the same resolved URL, identity and digest. Fetch missing cached content again. Apply withdrawals and default changes even when reusing descriptor bytes.
3. Commit the search index and sync state together after full validation. On interruption or digest mismatch during deployment preserve the previous verified state. On recovery discard uncommitted changes and retry from the root.

Omission alone does not withdraw a release. A matching withdrawal record in the source version listing suffices. Remove the result and retain the withdrawal to prevent replay. Hide results from revoked sources.

## Pending acceptance cases

| ID | Exercise | Expected result |
| --- | --- | --- |
| F01 | Publish two versions on each backend. | Both resolve through the same reader. |
| F02 | Omit a data file or interrupt staging. | The previous listing survives. |
| F03 | Restore a static registry and publish again. | Publisher ID and previous versions survive. Conflicts fail. |
| F04 | Publish directly to storage or push a commit. | No registry changes. |
| F05 | Harvest matching names from two approved registries. | Distinct origins, no re-export. |
| F06 | Change descriptor bytes or redirect outside policy. | Reject the batch and retain the checkpoint. |
| F07 | Omit a release, then explicitly withdraw it. | Retain until withdrawal, then block replay. |
| F08 | Generate the first local publication. | The root listing appears locally. No upload occurs. |
| F09 | Sync two branches and add a version to one. | Digests change up to the root. Skip the unchanged branch. |
| F10 | Introduce cycles, duplicates or cross-origin child references. | Reject the batch and retain the previous index. |
| F11 | Open by name, immutable URL and locked reference. | All skip the root. Only name lookup reads the version listing. |
| F12 | Evict cached content or change the URL or identity with the same digest. | Revalidate without relying on the prior result. |
| F13 | Interrupt deployment before updating a parent, poll, then resume deployment. | Preserve both index and sync state during the mismatch and update both on retry. |
| F14 | Withdraw a release without changing its files. | Digests change up to the root. Remove the search result. |
| F15 | Submit pending proposals in both modes and try direct URLs. | No public files, listings or search results. Hosted submission returns pending and an ID. |
| F16 | Race two writers against one branch generation. | Only one succeeds. The other stops without overwriting it. |
| F17 | Resume stale CI after a newer deployment. | The published state never rolls back. |
| F18 | Submit to a local proposal branch, review, merge and export. | Submission only commits. Exporting current main still requires separate deployment. |
| F19 | Submit two initial datasets concurrently under one handle. | Both proposals share one publisher ID and can merge. |
| F20 | An editor submits a proposal and attempts direct writes to shared main and public storage. | Only submission succeeds. Operator permissions reject both writes. |
| F21 | Replace a proposal after approval under mandatory review. | The service or integration job waits for approval of the new ID. Published files stay unchanged. |
| F22 | Export from personal main without a proposal branch or CI. | Local files are generated. The published site stays unchanged until deployment. |
| F23 | Register a public descriptor URL and change its contents before approval. | Digest mismatch blocks listing. Access on the original site stays unchanged. |
| F24 | Resolve `example/coffee_shop@1.0.0` and `./example/coffee_shop@1.0.0/datapackage.json` with the matching directory present. | Only the first contacts the registry. The second reads the literal path. |
| F25 | Prefix the handle with `@` or leave the version suffix empty. | Reject before network access or lock mutation. |
