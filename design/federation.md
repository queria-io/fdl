# Static catalogs and registry sync

[日本語](federation.ja.md) · [DCAT profile](../docs/spec/catalog.md) · [Registry protocol](../docs/spec/registry.md) · [Release format](../docs/spec/index.md)

## Publication

One project owns one dataset and its history. A publisher maintains a reviewed list of immutable release URLs separately. After transfer with `fdl push`, the publisher or CI runs `fdl catalog build --from URL --from URL --output DIR` with the complete list. Validate all descriptors, then generate `index.html` and `catalog.jsonld` together in staging. Deploy only a complete build. This step neither copies tables nor contacts a registry.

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

Open service decisions include polling intervals, resource limits and proof of control for a source.
