---
title: datapackage.lock
---

A project without dependencies can omit this file. Otherwise store UTF-8 JSON with unique keys. The example shows the shape of a local installation. Replace the illustrative digest with the hash of the exact descriptor bytes.

```json
{
  "roots": {"geo": "p1"},
  "datasets": {
    "p1": {
      "publisher": "local:places",
      "name": "places",
      "version": "1.0.0",
      "descriptor": "../releases/places/versions/1.0.0/datapackage.json",
      "hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
      "dependencies": {}
    }
  }
}
```

## Resolution

- `roots` maps SQL aliases to file-local keys in `datasets`. Each node maps its own dependency aliases to keys in the same file. Only roots are visible as top-level SQL names.
- Identify releases by publisher, dataset name and version. Assign unregistered sources a stable project-local publisher key. Resolve local descriptor paths from the project root. Use the [dataset hash encoding](/spec/) for descriptor bytes.
- A release descriptor may declare an `fdl:dependencies` object mapping aliases to exact pins with `publisher`, `name`, `version`, `descriptor` and `hash`. Use immutable HTTPS descriptor URLs for exported pins. Follow these pins recursively without executing project code. Local installations alone never add exported pins.
- Reject missing nodes, cycles, alias collisions and conflicting digests for the same release. Replace the lock atomically after verifying the entire graph. Preserve unrelated roots. A missing or withdrawn release fails resolution. Never substitute a newer release.
- For a registry reference, record the stable publisher ID, exact dataset name and version, immutable HTTPS descriptor URL and registered digest. Do not resolve the handle again to substitute a different publisher or release when reading a lock.

## Update settings by alias

`datasets` always records the exact resolved version. Only unversioned registry installs add an alias and its HTTPS version listing URL to the top-level `tracking` object. In this excerpt, both aliases currently point to the same release.

```json
{
  "roots": {"monthly": "p1", "daily": "p1"},
  "tracking": {"daily": "https://queria.io/example/coffee_shop/datapackage.json"}
}
```

`fdl update` updates only `daily`. The alias `monthly` stays on `p1`. Every key in `tracking` must exist in `roots`. Missing entries are pinned. If `tracking` is absent, all aliases are pinned. Ordinary reads never fetch the listing.
