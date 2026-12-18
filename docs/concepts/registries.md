---
title: Registries
---

A registry stores versioned datasets and serves each release as a [static database](/concepts/static-database). Publishing a dataset automatically lists it in that registry’s [catalog](/concepts/catalogs).

## What each repository tracks

A city publishes its population statistics and facilities directory through one registry.

| Repository | What a commit records |
| --- | --- |
| Population | Changes to figures and column descriptions |
| Facilities | New facilities, relocations and other edits |
| City registry | Which releases of each dataset to list |

When the editor runs `fdl publish @city/population --tag 1.1.0`, the registry receives the files and listing information for `1.1.0`. The population project keeps its own editing history.

## Who decides when a release goes live?

FDL provides branches and merges. The operator decides who can update `main` and whether changes require review. Static files alone cannot enforce approval.

| Operator | How a release goes live |
| --- | --- |
| Individual | The owner commits directly to `main`, exports locally and deploys the files. |
| Municipality | An editor submits a branch. An administrator reviews and merges it. CI deploys from `main`. |
| queria.io | The service publishes directly or holds the proposal for approval according to the organization’s policy. |

The [self-hosting guide](/guides/registry) shows how to separate editor and administrator permissions.

If both editors submit changes at once, the registry can merge the two datasets independently. FDL generates the catalog’s `datapackage.json` from the merged state.

## Share a name and version

`@example/coffee_shop@1.0.0` identifies version `1.0.0` of `coffee_shop` from `@example`. The same reference selects the original release after the [publisher](/guides/registry) adds another version.

The official CLI defaults to [queria.io](/integrations/queria). For a self-hosted FDL registry, [select the same registry](/reference/configuration) when publishing and installing. The same handle can identify different publishers across registries.

Installation records the publisher ID, version, descriptor URL and digest in the [lockfile](/spec/lock).

## Host a registry with static files

[Generate the registry files](/guides/registry) and serve them over HTTPS. Readers follow the same [two steps](/spec/registry) as on queria.io.

1. Read `/example/coffee_shop/datapackage.json` for the location and digest of `1.0.0`.
2. Open `versions/1.0.0/datapackage.json` for table names and Iceberg metadata locations.

The root `/datapackage.json` serves only catalog browsing and harvesting. When you publish a version, FDL updates the `coffee_shop` version list and [records its new hash in the catalog](/concepts/catalogs).

## Distribute files directly

Readers can open a [release in a shared folder or object store](/guides/share) by path or URL. Direct distribution leaves registry catalogs unchanged.
