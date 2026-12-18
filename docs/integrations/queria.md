---
title: queria.io
---

The official CLI uses queria.io by default. [Publish a tagged dataset](/guides/registry) to store its files on queria.io and list it in the publisher’s catalog. Check [registry settings](/reference/configuration) first.

## Publish an update

After publishing `@example/coffee_shop@1.0.0`, edit the data in `coffee_shop/`. Use your own handle.

```sh
fdl build
fdl tag 1.0.1
fdl publish @example/coffee_shop --tag 1.0.1
```

The catalog now lists both versions. Projects pinned to `1.0.0` keep using it. In a project that installed the dataset as `cafe`, run the following to switch versions.

```sh
fdl update cafe --from @example/coffee_shop@1.0.1
```

## Search across registries

Both queria.io and static registries serve their catalogs at `GET /datapackage.json`. For harvesting, queria.io periodically fetches catalogs only from FDL-compatible registries approved by an administrator. It checks each release descriptor’s digest and references before indexing the release. Withdrawal requires `fdl:withdrawn` set to `true`. Omission alone does not withdraw a release.

Search results identify the source registry. Use its origin with `--registry` to install the release directly from the source. Harvesting indexes metadata only. See the [registry protocol](/spec/registry).
