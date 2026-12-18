---
title: Registries
---

A registry stores versioned datasets and serves each release as a [static database](/concepts/static-database). Publishing a dataset automatically lists it in that registry’s [catalog](/concepts/catalogs).

## Share a name and version

`@example/coffee_shop@1.0.0` identifies version `1.0.0` of `coffee_shop` from `@example`. The same reference selects the original release after the [publisher](/guides/registry) adds another version.

The official CLI defaults to [queria.io](/integrations/queria). For a self-hosted FDL registry, [select the same registry](/reference/configuration) when publishing and installing. The same handle can identify different publishers across registries.

Installation records the publisher ID, version, descriptor URL and digest in the [lockfile](/spec/lock).

## Distribute files directly

Readers can open a [release in a shared folder or object store](/guides/share) by path or URL. Direct distribution leaves registry catalogs unchanged.
