---
title: queria.io
---

queria.io is the default [registry](/concepts/registries) for the FDL CLI. Find a dataset in the catalog and install it using the publisher handle and dataset name.

## Install a dataset

Try the [Getting Started](/getting-started) sample in an empty directory.

```sh
fdl install example/coffee_shop
fdl duckdb --ui
```

`example` is the publisher handle and `coffee_shop` is the dataset name. In DuckDB UI, query the sales table as `coffee_shop.main.sales`.

Omitting the version selects the publisher’s default release. If there’s no default or you need a specific version, use a name such as `example/coffee_shop@1.0.0`.

## Host your data on queria.io

After [tagging your dataset](/guides/publish), authenticate with an account that can publish under your handle. Replace `example` below with your handle.

Check the [registry setting](/reference/configuration) in `coffee_shop/`.

```sh
fdl config get example:registry
```

If the command prints `https://queria.io`, publish the tagged release.

```sh
fdl publish example/coffee_shop --tag 1.0.0
```

queria.io stores the release and lists it in the catalog. If the command returns `pending` and a commit ID, the proposal [awaits review](/guides/registry). Readers can install the release after approval and deployment.

After correcting the data, publish a new version. The original `1.0.0` remains available.

```sh
fdl build
fdl tag 1.0.1
fdl publish example/coffee_shop --tag 1.0.1
```

## Register a dataset hosted on your site

If you [exported and published a static site](/guides/site) with its public HTTPS URL in `--base-url`, select a publisher on queria.io and register the fixed HTTPS URL of the version’s `datapackage.json`.

```text
https://data.example.org/coffee_shop/1.0.0/dataset/datapackage.json
```

A site homepage or `latest` cannot identify a fixed release. queria.io checks your publishing rights and control of the host, verifies the release and records its URL and hash.

Your site continues to serve the data. Listing review leaves access to your site unchanged. Keep the registered files intact and register each new version at a separate URL.

## Update an installed dataset

Projects keep using the version recorded in [datapackage.lock](/spec/lock) when a new release appears. Run updates in the directory where you installed the dataset.

If you omitted the version during installation, update to the publisher’s current default with this command.

```sh
fdl update coffee_shop
```

Regular updates skip installations pinned to a version such as `@1.0.0`. Use `--from` to switch to `1.0.1` and pin it.

```sh
fdl update coffee_shop --from example/coffee_shop@1.0.1
```

If you [set an alias with `--as`](/guides/dependencies), use it immediately after `fdl update`.

## Install from another registry

queria.io periodically [harvests metadata](/spec/registry) from FDL-compatible registries approved by an administrator. Search results identify the source registry, which continues to serve the data.

Set `--registry` to the source URL shown in the search results.

```sh
fdl install example/coffee_shop@1.0.0 --registry https://registry.example.org
```
