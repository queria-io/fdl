# Registry publication and catalog harvesting

[日本語](federation.ja.md) · [Registry protocol](../docs/spec/registry.md) · [Release format](../docs/spec/index.md)

Each project owns one dataset. The registry generates its catalog from published releases. Every listed dataset must open as a static database.

## Shared read path

Static registries and queria.io generate two listings using the Data Package 2.0 [Data Catalog recipe](https://datapackage.org/recipes/data-catalog/) with `profile: data-package-catalog`. Both are absent before first publication.

Each item in `resources` carries a unique local alias `name`, `profile: data-package`, `format: json`, `fdl:handle` (without `@`), `fdl:name` and the permanent publisher URL `fdl:publisher`.

### Dataset listing

Use `GET /datapackage.json` for browsing and harvesting only. Each dataset has one entry whose `path` points to a mutable version listing such as `example/coffee_shop/datapackage.json`. Omit hashes and version fields. The optional `fdl:next` is a relative reference to the next page on the same origin. Reject cycles, duplicates across pages and cross-origin navigation.

### Version lookup

1. Resolve names directly with `GET /HANDLE/NAME/datapackage.json`, skipping the root. Each entry identifies one release. Verify the handle, dataset name, publisher identity and origin.
2. Match `fdl:version` exactly. Where unversioned lookup is supported, require exactly one active entry with `fdl:default` set to true. Reject any selected entry with `fdl:withdrawn` set to true. Both flags are optional booleans.
3. Validate `hash` and the immutable `path` (for example `versions/1.0.0/datapackage.json`) before fetching the release descriptor. Verify its exact bytes against the digest and check its name and version. Direct immutable URLs and locked references bypass both listings.

## Publication

Pin a local tag using the [build rules](build.md). Verify the dataset name. Stage only the tagged release with its version, excluding history and scripts. Apply the [file reuse rules](storage.md). Verify the Iceberg metadata and data files before exposing the release. Identical retries succeed. Reject conflicting content and version reuse after withdrawal.

`fdl publish @HANDLE/NAME [--tag VERSION] [--registry URL]` uses the registry's publishing mechanism (default `queria.io`). Check publisher authorization before publishing the release, then the version listing, then the root if needed. Enforce the same visibility for reads and search. Uploads are service-specific.

For static hosting, generate files locally:

```sh
fdl publish @example/coffee_shop --tag 1.0.0 --registry https://registry.example.org --output ../registry
```

1. Serialize all writers, including CI deployments. Restore the entire previous registry in a dedicated local directory. Start empty only for a new registry. Validate existing files before updating.
2. Generate the publisher ID on first publication for a handle. Preserve it across releases and withdrawals. Keep all prior entries. Write immutable release files first, then atomically replace the version listing. Add a root entry only for a new dataset. Adding or withdrawing a version leaves the root unchanged. For withdrawals preserve identity, path and digest in the version listing and set `fdl:withdrawn` to true.
3. The command performs no deployment. Deploy separately in the same order. Retry incomplete switches after failure. A retry must start from the same publisher identity and current registry state.

`fdl push` transfers development history. `fdl publish PREFIX` writes directly to storage. Neither updates the registry. [Preview and site export](catalog.md) show one dataset.

## Harvesting

Poll only administrator-approved FDL registries. Validate every root page. Recheck each dataset’s version listing even when the root is unchanged. Match identities across listings and verify public releases via the shared read path. Check readability and restrict every request and redirect to approved public destinations. Never forward credentials. Reject changes to immutable identities.

Index results by origin, publisher ID, name and version. Link to the original registry for installation. Keep imported entries out of the local release namespace and generated listing to prevent recursive harvesting.

Serialize polls per source. Commit search updates and the checkpoint together. Preserve the previous state on failure. Omission alone does not withdraw a release. A matching withdrawal record in the source version listing suffices. Remove the result and retain the withdrawal to prevent replay. Hide results from revoked sources.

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
| F09 | Add a version without changing the root. | Harvesting detects the new version. |
| F10 | Introduce pagination cycles or duplicate entries. | Reject the batch and retain the previous index. |
| F11 | Open by name, immutable URL and locked reference. | All skip the root. Only name lookup reads the version listing. |
