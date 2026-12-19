---
title: Registries
---

A registry distributes datasets by publisher, name and version. Published datasets appear in the registry’s [catalog](/concepts/catalogs).

## Get a dataset

FDL uses [queria.io](/integrations/queria) by default. To get the `coffee_shop` dataset from the publisher `example`, run:

```sh
fdl install example/coffee_shop
```

FDL selects the release the publisher marked as the default. If there is no default or you need a specific version, specify it as `example/coffee_shop@1.0.0`.

The same handle can identify different publishers across registries. Use [`--registry` to select your organization’s registry](/reference/configuration).

## How a release reaches the catalog

The dataset and the registry each have their own FDL repository. The dataset repository tracks changes to data and descriptions. The registry repository tracks which releases to list and where to find them.

To publish the release [tagged](/concepts/versioning) `1.0.0` to queria.io, run:

```sh
fdl publish example/coffee_shop --tag 1.0.0
```

`fdl publish` sends only the selected release. The development history stays in the dataset repository. The registry validates the release and records the listing.

- If direct publication is allowed, the registry commits the listing to its `main` branch.
- If review is required, the registry commits the proposal to a private branch and returns `pending` and the registry commit ID. After approval, the operator merges the change into `main`.

The catalog updates when the registry deploys `main`. Publishers need no separate catalog editing step. [Distributing files directly](/guides/share) to a shared folder or object store leaves the catalog unchanged.

## Host a registry with static files

A [self-hosted registry](/guides/registry) can serve static files over HTTPS. Readers install datasets the same way as on queria.io. No publishing API is required.

1. In the dataset project, run `fdl publish example/coffee_shop --tag 1.0.0 --repository ../registry`. This commits the listing to the current branch of the local registry checkout.
2. In the registry repository, bring the changes into `main`. On `main`, run `fdl export --registry --output ../public` to generate the releases and listings in an empty directory.
3. The operator or CI deploys the generated files. The export excludes private history and pending proposals.

An individual can commit directly to `main`. Teams can use separate branches and have an administrator [merge](/reference/cli#fdl-merge) reviewed changes. FDL combines edits to different datasets and stops if edits to the same dataset disagree.

The operator uses storage permissions or CI to control who can update `main` and enforce review requirements.

## Dataset and version lists

Each `datapackage.json` serves a different purpose.

| Purpose | Example path |
| --- | --- |
| Browse the catalog | `/datapackage.json` |
| Select a version of `coffee_shop` | `/example/coffee_shop/datapackage.json` |
| Open the tables in `1.0.0` | `/example/coffee_shop/versions/1.0.0/datapackage.json` |

`fdl install example/coffee_shop@1.0.0` goes straight to the version list for `coffee_shop`. FDL follows the release URL in that list, verifies the descriptor against its hash and records the publisher ID, version, URL and hash in the [lockfile](/spec/lock).

The root list supports browsing and [harvesting between FDL registries](/concepts/catalogs). Each dataset entry includes the hash of its version list so a harvester can tell which lists changed since the last sync. See the [registry protocol](/spec/registry) for details.
