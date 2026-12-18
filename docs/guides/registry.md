---
title: Register a dataset by name
---

A [registry](/concepts/registries) lets readers use a name instead of a URL. You can skip registration if you only share files or URLs.

## Check the published release

[Publish the release](/guides/share) at a permanent HTTPS URL. For a [static site](/guides/site), export with the final `--base-url` and use the descriptor under `dataset/`. Verify that a reader can open it without your credentials.

## Register the URL

Replace both example hosts and the handle below. Authenticate with a registry that grants you publishing rights for that handle. Run the command from `coffee_shop/`. The registry reads the version from the hosted `datapackage.json`.

```sh
fdl registry publish @example/coffee_shop --from https://data.example.org/coffee_shop/1.0.0/datapackage.json --registry https://registry.example.org
```

This sends the release reference. The files stay on the data host. Retry an identical registration after a connection failure. If the URL or content changed, publish a new version.

## Check from a separate project

```sh
fdl install @example/coffee_shop@1.0.0 --as cafe --registry https://registry.example.org
fdl preview
```

Open the printed URL and run this query in the SQL editor. Stop the preview with Ctrl+C in the terminal when you finish.

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC;
```

Check the URL and digest in [datapackage.lock](/spec/lock). The SQL alias remains `cafe` when you [update the dependency](/guides/dependencies). See [configuration](/reference/configuration) to reuse a registry or [Queria](/integrations/queria) for the default service.

## Register a catalog of datasets

Each project manages one dataset. To list several datasets under one publisher, build a [catalog](/concepts/catalogs) in a separate directory. Review the releases and supply the URLs for every version you want to list.

```sh
fdl catalog build \
  --from https://data.example.org/coffee_shop/1.0.0/datapackage.json \
  --from https://data.example.org/stores/2.0.0/datapackage.json \
  --output catalog/
```

Deploy the contents of `catalog/` to `https://data.example.org/catalog/` and check the listing in a browser. The [DCAT 3 catalog](/spec/catalog) is usable on its own.

To register future releases automatically, submit the catalog URL to a registry that supports synchronization. This example uses [Queria](/integrations/queria) with the default settings.

```sh
fdl registry publish @example --from https://data.example.org/catalog/catalog.jsonld
```

For subsequent updates, rebuild the complete listing and deploy it at the same URL. Removing an entry from the list does not revoke a registered version.
