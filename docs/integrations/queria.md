---
title: Queria
---

The official CLI uses Queria for names by default. Check your [registry settings](/reference/configuration) before publishing. For another provider, follow the [registry guide](/guides/registry).

One static site can serve both readers and FDL clients. The publisher hosts the files. Queria lists a name, a version and a link to the verified release. Registration is optional.

## Publish the coffee shop site

Use the [coffee shop project](/getting-started) tagged `1.0.0`. Choose a permanent HTTPS directory for version `1.0.0`. Replace the example origin and publisher handle below with your own.

```sh
fdl export --site --tag 1.0.0 --base-url https://example.org/coffee_shop/1.0.0/
```

Deploy the contents of `site/` to that directory using your static host’s deployment process. Keep the directory intact on later deployments. The export command itself makes no network writes.

| Reader | URL |
| --- | --- |
| Browser | `https://example.org/coffee_shop/1.0.0/` |
| FDL client | `https://example.org/coffee_shop/1.0.0/dataset/datapackage.json` |

Open the site with the local preview stopped. Then, from a separate parent directory, check the release without Queria.

```sh
fdl init report
cd report
fdl install https://example.org/coffee_shop/1.0.0/dataset/datapackage.json --as cafe
fdl preview
```

Open the printed URL and run this query in the SQL editor. Stop the preview with Ctrl+C in the terminal when you finish.

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC;
```

Expect Latte (15) and Espresso (12). Check [range requests](/guides/share) and cross-origin access for external browser clients. Check the host’s file limits, including the query engine. If exporting with `--from`, use the original release URL instead. That site has no bundled dataset.

## Register the release

Return to the publisher’s `coffee_shop/` project. Authenticate with Queria as a publisher authorized for `@example`. Review the release and its license before making it discoverable.

```sh
fdl registry publish @example/coffee_shop --from https://example.org/coffee_shop/1.0.0/dataset/datapackage.json
```

This registers an already public release. Queria verifies the publisher’s authority, the public descriptor and its release references. It records the publisher ID, name, version, URL and descriptor SHA-256. The data files stay on your host. Registration neither uploads the site nor changes access permissions.

## Use the registered name

In a fresh consumer project, replace the URL installation above with this command. The same SQL works unchanged.

```sh
fdl install @example/coffee_shop@1.0.0 --as cafe
fdl preview
```

Repeat the query above, then stop the preview with Ctrl+C. You can also [attach the registered release in DuckDB](/integrations/duckdb) without creating a project.

To work in a separate directory, run the following from a parent directory instead.

```sh
fdl clone @example/coffee_shop@1.0.0 cafe_analysis
cd cafe_analysis
fdl preview
```

Open the printed URL and run this query in the SQL editor. Stop the preview with Ctrl+C in the terminal when you finish.

```sql
SELECT product, revenue FROM coffee_shop.main.sales ORDER BY revenue DESC;
```

The new project pins the release as a dependency. Add your own tables there. Cloning does not recover the publisher’s source CSV files, SQL models or Git history. Use the source repository to edit the original build.

## Publish an update

Build and tag a new commit, export and deploy it under a new URL, then register that URL. If registration fails, fix the error and retry without redeploying unchanged files. Keep older versions available. To change the selection in `report/`, run:

```sh
fdl update cafe --from @example/coffee_shop@1.0.1
```

Restart `fdl preview` in `report/` to check the updated `cafe` tables. The separate clone still uses version `1.0.0`.

## Sync a catalog with Queria

When you [register a catalog URL](/guides/registry), Queria verifies the publisher’s authority and the source, then periodically fetches the [DCAT 3 listing](/spec/catalog). Registering a single release does not enroll future versions.

Queria verifies each new release’s `datapackage.json` and its references before indexing the metadata. Readers can search across publishers and fetch data directly from the source.

Queria rejects changes to a registered version’s URL or digest. If fetching or validating the catalog fails, existing registrations remain intact. Withdrawing a registered version requires an explicit publisher action even if the entry disappears from the listing.
