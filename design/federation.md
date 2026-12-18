# Static catalogs and registry sync

[日本語](federation.ja.md) · [DCAT profile](../docs/spec/catalog.md) · [Registry protocol](../docs/spec/registry.md) · [Release format](../docs/spec/index.md)

## Catalog projects

Each dataset project has its own history. Manage the selected releases in a separate catalog project's `datapackage.json`. Its `$schema` selects Data Package 2.0. Dispatch on `profile: data-package-catalog` from the [Data Catalog recipe](https://datapackage.org/recipes/data-catalog/) before planning any table builds.

1. `fdl init city-catalog --catalog` starts with an empty `resources` array in a draft. Set `$schema` on the first addition. Reject empty builds because the Data Package 2.0 schema requires at least one resource.
2. `fdl add URL` fetches the release descriptor at an immutable HTTPS URL and validates its name and version. Append one resource with a generated unique local alias as `name`, the URL as `path`, SHA-256 of the original bytes as `hash`, `profile` set to `data-package` and `format` set to `json`. Append an ordinal to the dataset name, e.g. `population-1`. Keep assigned aliases stable across reordering and removals. Repeating the same URL and content is a no-op. Reject a different URL or content for an existing dataset name and version before editing the file.
3. `fdl build` verifies every reference and digest, grouping releases by the name in the referenced descriptor. Resource aliases are local to the catalog. Save a local catalog commit and emit only `dist/catalog.jsonld`. Preserve the previous commit and output on failure.
4. `fdl preview` renders the saved listing. `fdl export --site` writes `site/index.html` and `site/catalog.jsonld` from the same commit without requiring a catalog tag. Neither command refetches descriptors or copies tables. Deployment and registration remain separate operations.

Use [DCAT 3](https://www.w3.org/TR/vocab-dcat-3/) in JSON-LD. Give each dataset a stable URI. Link each release via `dcat:hasVersion` to a dataset with its own URI and `dcat:version`. Its distribution identifies the FDL format with `dct:conformsTo` set to `https://fdl.queria.io/spec/`. The `dcat:accessURL` points to the release descriptor. Derive metadata from that Data Package 2.0 file. Never infer the default release from list order.

## Registration and trust

- `fdl registry publish @HANDLE/NAME --from URL` requests one registration. A registered release needs no catalog.
- `fdl registry publish @HANDLE --from CATALOG_URL` explicitly authorizes recurring imports on a supporting service. Queria is the default. Scheduling and cross-catalog search are service features outside the core registration API.
- Bind the authorized publisher ID to the approved source and allowed delivery origins. Check authorization again at sync time. Catalog metadata alone cannot grant rights. Apply registry URL checks to every fetch and redirect. Never forward credentials or load arbitrary remote JSON-LD contexts.

## Import

1. Fetch the full catalog, using a stored ETag when available. On HTTP 304 keep the last successful import. Limit response size and processing time.
2. Validate the catalog and new release descriptors against the release contract. Match names and versions, calculate SHA-256 over the original descriptor bytes and check referenced metadata. Store search metadata and immutable references. Readers fetch data from the publisher.
3. Apply the same registration checks as a single release. An identical retry succeeds. Reject a different URL or digest for the same publisher, name and version. Keep the previous search results and checkpoint on failure. Retry idempotently, including after partial registrations.
4. Switch the search index and checkpoint together after success. Serialize imports per source so a stale job cannot replace newer results. Missing entries trigger a listing review. Only explicit authorized withdrawal disables resolution. Stopping sync preserves existing registrations.

Legacy repositories with `HEAD`, `version.json` and `tables.json` are compatibility fixtures. Production registration requires the tagged descriptor and its digest. A moving branch cannot identify a release.

## Acceptance cases (pending)

| Case | Exercise | Expected result |
| --- | --- | --- |
| F01 | Build a catalog for two projects and three releases. | Two stable dataset identities, three version links, no change to either history. |
| F02 | Add a version, interrupt sync and retry. | Existing releases still resolve. The new version appears once after success. |
| F03 | Substitute descriptor bytes or redirect to an unapproved origin. | Reject the import and preserve the checkpoint. |
| F04 | Omit a release, then explicitly withdraw it. | Omission alone preserves resolution. Withdrawal returns 410. |
| F05 | Submit a review commit or legacy branch URL as a release. | Reject before registration. |
| F06 | Add a URL twice, change its contents and rebuild. | One entry remains. Digest validation fails and the last output survives. |
| F07 | Disconnect after building, preview and export the site. | Both show the same listing. The exported JSON-LD matches the build output. |

Open service decisions include polling intervals, resource limits and proof of control for a source.
