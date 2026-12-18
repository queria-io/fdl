# Registry publication and catalog harvesting

[日本語](federation.ja.md) · [Registry protocol](../docs/spec/registry.md) · [Release format](../docs/spec/index.md)

Each project owns one dataset. The registry derives its catalog from published releases. Every listing must open as a static database. A raw file, an API or a development branch alone cannot qualify.

## Publish one release

1. `fdl publish @HANDLE/NAME [--tag VERSION] [--registry URL]` selects the configured registry (default `queria.io`). Verify authority over the handle and match the project name. Pin a local tag using the [build rules](build.md).
2. Stage only that release in registry-managed storage. Apply the [file reuse rules](storage.md). Exclude development history and scripts. Set `version` from the tag. Keep unverified uploads private.
3. Submit the immutable descriptor URL and exact byte digest as `descriptor` and `hash` to `PUT /v1/datasets/{handle}/{name}/versions/{version}`. Accept only a release managed by this registry for this publisher. Recheck authorization, identity, digest and readability of the Iceberg metadata and data files before committing.
4. Commit the release and its catalog entry together. Derive the listing from the verified Data Package 2.0 descriptor and enforce the same visibility on search and reads. A retry of the same URL and digest succeeds. A conflict returns 409. Reclaim abandoned uploads only after checking active operations and retained references.

`fdl push` transfers development history. `fdl publish PREFIX` writes directly to storage. Neither changes the registry. [Preview and site export](catalog.md) show one dataset.

## Harvest another registry

An administrator authorizes a compatible FDL registry and its delivery origins. The receiving registry indexes public metadata for search. The source retains the data and handles version lookup. Imported datasets keep their original identities.

1. Serialize polls per source. Fetch `GET /v1/datasets`. Both `releases` and `withdrawn` contain exact release records with an additional `handle`. Include only the source's own public releases and withdrawals. Never re-export harvested entries.
2. For each active record, require an identical exact GET result after removing `handle`. Check the publisher origin, name, version, immutable URL, digest and static database references. Restrict every request and redirect to authorized public destinations. Never forward credentials. Reject changes to a known immutable identity.
3. Key results by source origin, publisher ID, name and version. Link to the original registry for installation. Omission alone never withdraws a release. Confirm explicit withdrawals against the known identity and HTTP 410, then remove the search result and retain a tombstone to prevent replay.
4. Commit search updates and the checkpoint together. On failure preserve the last verified state and retry. Disable results from revoked sources. Never fall back to a different registry on a failed read.

## Pending acceptance cases

| ID | Exercise | Expected result |
| --- | --- | --- |
| F01 | Publish two tags of one dataset. | One catalog entry, two exact releases, no history. |
| F02 | Interrupt upload or omit a referenced data file. | No new listing or resolvable release. |
| F03 | Retry an identical PUT, then change the digest. | One listing, then 409 on conflict. |
| F04 | Publish directly to storage or push a commit. | No registry changes. |
| F05 | Harvest matching names from two approved registries. | Distinct origins, no local releases or re-export. |
| F06 | Change descriptor bytes, redirect outside policy or fail exact lookup. | Reject the batch and retain the checkpoint. |
| F07 | Omit a release, then report withdrawal with 410. | Retain the result until confirmation, then block replay. |

Open decisions include upload transport, polling intervals, resource limits and proof of source control.
