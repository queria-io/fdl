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

Add `--registry https://registry.example.org` to both `fdl publish` and `fdl install`, replacing the example origin. [Publishing to a storage path](/guides/share) alone creates no registry entry.
