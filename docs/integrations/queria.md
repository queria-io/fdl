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

queria.io periodically harvests metadata only from FDL-compatible registries approved by an administrator.

1. Read the dataset list at `/datapackage.json`. Follow each `fdl:next` relative path on the same origin until all pages have been read.
2. Check each dataset’s version list at its `path`, such as `example/coffee_shop/datapackage.json`. Do this on every pass because new versions leave the dataset list unchanged.
3. Verify the release descriptor’s digest and references before indexing it. Treat a release as withdrawn only when `fdl:withdrawn` is `true`.

Search results identify the source registry. Use its origin with `--registry` to install the release directly from the source. Harvesting indexes metadata only. See the [registry protocol](/spec/registry).
