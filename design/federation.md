# Registry publication and catalog harvesting

[日本語](federation.ja.md) · [Registry protocol](../docs/spec/registry.md) · [Release format](../docs/spec/index.md)

Each project owns one dataset. The registry generates its catalog from published releases. Every listed dataset must open as a static database.

## Shared read path

Static registries and queria.io serve `GET /datapackage.json`. This generated Data Package 2.0 file follows the [Data Catalog recipe](https://datapackage.org/recipes/data-catalog/) with `profile: data-package-catalog`. No separate project is needed. Before the first publication the file is absent.

Each item in `resources` represents one release.

- `name` is a unique alias within the listing. Use `profile: data-package` and `format: json`.
- `path` is an immutable relative reference from the listing or an HTTPS URL. Verify the exact release descriptor bytes against `hash`.
- Match `fdl:handle` (without `@`), `fdl:name` and `fdl:version` exactly. Verify the permanent `fdl:publisher` URL against the registry origin and check the descriptor's name and version.
- The optional flags `fdl:default` and `fdl:withdrawn` are booleans. Only a single active default can satisfy an unversioned lookup. Never infer one from ordering. For withdrawal retain the original identity, path and digest with `fdl:withdrawn` set to true. Reject withdrawn releases even if files remain accessible.

## Publication

Pin a local tag using the [build rules](build.md). Verify the dataset name. Stage only the tagged release with its version, excluding history and scripts. Apply the [file reuse rules](storage.md). Verify the Iceberg metadata and data files before exposing the release. Identical retries succeed. Reject conflicting content and version reuse after withdrawal.

`fdl publish @HANDLE/NAME [--tag VERSION] [--registry URL]` uses the registry's publishing mechanism (default `queria.io`). Check publisher authorization before committing the release and catalog entry together. Enforce the same visibility for reads and search. Uploads are service-specific.

For static hosting, generate files locally:

```sh
fdl publish @example/coffee_shop --tag 1.0.0 --registry https://registry.example.org --output ../registry
```

1. Serialize all writers, including CI deployments. Restore the entire previous registry in a dedicated local directory. Start empty only for a new registry. Validate existing files before updating.
2. Generate the publisher ID on first publication for a handle. Preserve it across releases and withdrawals. Keep all prior entries. Write immutable release files first, then atomically replace the root listing.
3. The command performs no deployment. Deploy files separately, switching the listing last. Retain the previous listing on failure. A retry must start from the same publisher identity and current registry state.

`fdl push` transfers development history. `fdl publish PREFIX` writes directly to storage. Neither updates the registry. [Preview and site export](catalog.md) show one dataset.

## Harvesting

Poll only administrator-approved FDL registries. Use the source listing to verify public releases via the shared read path. Check readability and restrict every request and redirect to approved public destinations. Never forward credentials. Reject changes to immutable identities.

Index results by origin, publisher ID, name and version. Link to the original registry for installation. Keep imported entries out of the local release namespace and generated listing to prevent recursive harvesting.

Serialize polls per source. Commit search updates and the checkpoint together. Preserve the previous state on failure. Omission alone does not withdraw a release. A matching withdrawal record in the source listing suffices. Remove the result and retain the withdrawal to prevent replay. Hide results from revoked sources.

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
