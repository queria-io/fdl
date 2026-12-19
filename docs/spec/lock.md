---
title: datapackage.lock
---

`datapackage.lock` records the exact dataset versions and locations a project uses. Ordinary reads use the saved descriptors and hashes without fetching registry listings. Projects without dependencies can omit the file.

## Two aliases for one release

In the [Registry API example](/reference/registry-api), the default version of `example/coffee_shop` is `1.0.0`. These commands use the illustrative registry from that example.

```sh
fdl install example/coffee_shop@1.0.0 --as monthly --registry https://registry.example.org
fdl install example/coffee_shop --as daily --registry https://registry.example.org
```

Both `monthly` and `daily` reference release `p1`. Only `daily` qualifies for regular updates because its install omitted the version.

```json
{
  "roots": {"monthly": "p1", "daily": "p1"},
  "datasets": {
    "p1": {
      "publisher": "https://registry.example.org/publishers/p42",
      "name": "coffee_shop",
      "version": "1.0.0",
      "descriptor": "https://registry.example.org/example/coffee_shop/versions/1.0.0/datapackage.json",
      "hash": "sha256:132edecaa71fdbdcbbe10569ca2b22478dbb33620ef236d36d975a789e5a3e07",
      "dependencies": {}
    }
  },
  "tracking": {
    "daily": "https://registry.example.org/example/coffee_shop/datapackage.json"
  }
}
```

The `hash` is the SHA-256 of the [release descriptor](/examples/coffee_shop/1.0.0/datapackage.json). In SQL, `monthly.main.sales` and `daily.main.sales` refer to the same table.

## Resolution

Store UTF-8 JSON with unique keys.

| Field | Meaning |
| --- | --- |
| `roots` | Maps direct dependency aliases to file-local keys in `datasets`. Only these aliases are visible as top-level SQL names. |
| `datasets` | One record per release, identified by `publisher`, `name` and `version` together. |
| `dependencies` within each dataset | Maps that release’s dependency aliases to keys in the same file’s `datasets`. |
| `tracking` | Optional. Maps updatable aliases in `roots` to their original HTTPS version list URLs. Omission pins every alias. |

Use the alias from `--as` as the key in `roots`, defaulting to the dataset name. On a [name collision](/guides/install), leave the lock unchanged and prompt for an unused alias.

- For registry installs, record the permanent ID (`fdl:publisher`) in `publisher`, the resolved immutable HTTPS URL in `descriptor` and the registered digest in `hash`.
- Assign other sources a stable project-local publisher key. Resolve local descriptor paths such as `../releases/places/versions/1.0.0/datapackage.json` from the project root.
- Compute `hash` over the descriptor bytes before parsing JSON. Encode it as `sha256:` followed by 64 lowercase hexadecimal digits. Fail on missing targets or digest mismatches without substituting another release.

If a [release descriptor](/spec/) declares `fdl:dependencies`, follow each alias’s fixed `publisher`, `name`, `version`, `descriptor` (immutable HTTPS URL) and `hash` recursively. Never execute project code. Local installs alone never add exported dependencies.

## Update settings by alias

| Operation | Behavior |
| --- | --- |
| `fdl update` | Update all aliases in `tracking` together. |
| `fdl update ALIAS` | Update only this alias. Skip pinned aliases and reject unknown aliases. |
| `fdl update ALIAS --from DESCRIPTOR` | Switch the source and apply the new tracking setting even if the release stays the same. |

Regular updates use the recorded list URLs even if registry settings change. Fetch each list once, verify the publisher ID and dataset name, and select the [single active default](/spec/registry). With no eligible aliases, succeed without network requests or writes.

If the default changes to `1.0.1`, running `fdl update daily` points `daily` at the new release. The `p1` record and hash used by `monthly` stay unchanged.

`--from` requires an alias. Specifying `handle/dataset` selects the current default immediately and records the list URL in `tracking`. A `handle/dataset@version`, HTTPS URL or local path removes that alias from `tracking` and pins it. See the [update examples](/guides/dependencies).

Preserve unrelated roots and follow each release’s fixed transitive dependencies. Reject missing nodes, cycles, alias collisions and conflicting digests for the same release. Replace the lock atomically after verifying the entire graph. Any failure leaves the original file unchanged.
