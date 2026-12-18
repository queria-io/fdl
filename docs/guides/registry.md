---
title: Publish to a registry
---

[Publishing to a registry](/concepts/registries) makes a dataset searchable in its [catalog](/concepts/catalogs). Readers can install a specific version by name.

## Publish the sample

Start with the [coffee shop project](/getting-started) tagged `1.0.0`. Check the license and every table and file included in the release. Authenticate with publishing rights for your handle and replace `@example` below. The [default registry](/reference/configuration) is [queria.io](/integrations/queria).

```sh
fdl publish @example/coffee_shop --tag 1.0.0
```

FDL stages the tagged release in registry storage. The registry checks `datapackage.json` and its files before listing the release. Development history stays separate. Retry with the same tag after a network error. Changes require a new version.

## Check from a separate project

```sh
fdl install @example/coffee_shop@1.0.0 --as cafe
fdl preview
```

Open the printed URL and run this query in the SQL editor. Stop the preview with Ctrl+C in the terminal when you finish.

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC;
```

Check the URL and digest in [datapackage.lock](/spec/lock). The SQL alias remains `cafe` when you [update the dependency](/guides/dependencies).

## Use another registry

For services that accept uploads, add `--registry https://registry.example.org` to both `fdl publish` and `fdl install`, replacing the example origin. [Publishing to a storage path](/guides/share) alone creates no registry entry.

## Host a static registry

Choose a dedicated directory and an HTTPS origin. Start with an empty directory. For updates, restore the entire published registry first. Run only one job at a time from restore through deployment, even when publishing different datasets.

```sh
fdl publish @example/coffee_shop --tag 1.0.0 --registry https://registry.example.org --output ../registry
```

With `--output`, FDL writes the release files and catalog locally. It assigns a publisher ID on first use and preserves it on updates. No separate catalog project is needed.

```text
registry/
├── datapackage.json              # Datasets
└── example/coffee_shop/
    ├── datapackage.json          # Versions
    └── versions/1.0.0/
        ├── datapackage.json      # Tables in this release
        └── tables/
```

1. Deploy `../registry/` with your hosting tool or CI job. Upload the release files, then the version list, then the dataset list. Adding a version to an existing dataset leaves the root list unchanged. Keep withdrawn versions marked in the version list and preserve the link from the root.
2. Open `https://registry.example.org/example/coffee_shop/datapackage.json`. Check that `path` for `1.0.0` points to `versions/1.0.0/datapackage.json`.
3. From a separate project, run the following command.

```sh
fdl install @example/coffee_shop@1.0.0 --as cafe --registry https://registry.example.org
```

When installing by name, FDL goes straight to the version list. It checks the publisher ID, withdrawal status and expected digest, then fetches the requested release descriptor and verifies its digest. Reading a release from a fixed URL or a lockfile skips both lists.
