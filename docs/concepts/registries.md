---
title: Registries
---

A registry resolves a dataset name and version to a release descriptor. A publisher can host the files on a static site and [register the release](/guides/registry) without moving the data.

## When do I need a registry?

A local path or an HTTPS descriptor URL works directly. To share a name instead, give readers the publisher handle, dataset name and version. For example, `@example/coffee_shop@1.0.0` identifies version `1.0.0` of the dataset published by `@example` in the selected registry.

The official CLI uses [Queria](/integrations/queria) by default. Use [`--registry`](/reference/configuration) to choose another compatible registry, such as a private registry. Identical names in different registries can refer to different publishers.

## Registration and synchronization

`fdl publish` writes a release to storage. Use `fdl registry publish` to [register a release](/guides/registry) by name.

Organizations can also register a [data catalog](/concepts/catalogs) URL with Queria to enable ongoing synchronization. This requires publisher authorization. Hosting a catalog alone never enables sync.

## After installation

The project [locks the release](/spec/lock), including its descriptor URL and digest. Switching registries does not change an existing selection. A registry entry cannot keep the underlying data available if the publisher deletes the files.

To implement a registry, see the [registry protocol](/spec/registry).
