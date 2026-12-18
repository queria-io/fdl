---
title: queria.io
---

The official CLI uses queria.io by default. [Publish a tagged dataset](/guides/registry) to store its files on queria.io and list it in the publisher’s catalog. Check [registry settings](/reference/configuration) first.

## Register a dataset hosted on your site

Select a publisher on queria.io and register the fixed HTTPS URL of the [published release](/guides/share)’s `datapackage.json`. A site homepage or `latest` cannot identify a fixed release.

queria.io verifies the release and records its URL and hash. Your site serves the data. Register each new version at a separate URL. Listing review does not affect access to the original site.

## Publish an update

After publishing `@example/coffee_shop@1.0.0`, edit the data in `coffee_shop/`. Use your own handle.

```sh
fdl build
fdl tag 1.0.1
fdl publish @example/coffee_shop --tag 1.0.1
```

If the organization requires review, `fdl publish` returns `pending` and the proposal commit ID. Only `1.0.0` remains available until approval on queria.io and deployment.

After deployment, the catalog lists both versions. Projects pinned to `1.0.0` keep using it. In a project that installed the dataset as `coffee_shop`, run the following to switch versions.

```sh
fdl update coffee_shop --from @example/coffee_shop@1.0.1
```

## Search across registries

queria.io periodically harvests metadata only from FDL-compatible registries approved by an administrator.

1. On the first pass, follow every reference from `/datapackage.json`. The root normally links directly to each dataset’s version list. Nested catalogs are optional.
2. Each `hash` contains the `sha256:` prefix and the SHA-256 digest of the referenced JSON’s exact bytes. On later passes, reuse a verified entry and its contents only if the resolved URL, identity and `hash` all match the verified values.
3. Verify the release descriptor’s digest and references before indexing it. Treat a release as withdrawn only when `fdl:withdrawn` is `true`.

Search results identify the source registry. Use its origin with `--registry` to install the release directly from the source. Harvesting indexes metadata only. See the [registry protocol](/spec/registry).
