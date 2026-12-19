---
title: Internal data catalog
---

Finance lists monthly sales in the company catalog. Reporting teams can check the period and currency, then choose which version to use in each report.

## Connect to the internal registry

This example assumes an internal [registry](/concepts/registries) that accepts `fdl publish`. Administrators restrict access to the catalog, descriptors, tables, statistics and other files. Check that unauthorized users cannot download files directly by URL.

Both the finance team and report authors [configure the registry](/reference/configuration) for the finance team's handle, `finance`, on their own machines. Substitute your internal URL and follow your organization's sign-in procedure.

```sh
fdl config set finance:registry https://internal.example.org
fdl config get finance:registry
```

Check that the printed URL points to the internal registry. This setting leaves other handles unchanged.

## Publish monthly sales

Finance records one row per month in `main.monthly`, with sales in the `revenue` column. Document the reporting period and currency in the [table and column descriptions](/guides/metadata), then run these commands in the sales project.

```sh
fdl build
fdl tag 1.0.0
fdl publish finance/sales --tag 1.0.0
```

If the registry returns `pending`, the release [awaits review](/guides/registry). Once approved, merged into `main` and deployed, version `1.0.0` appears under `finance/sales` in the [internal catalog](/concepts/catalogs).

## Pin a version for a report

Open `finance/sales` in the catalog and check the version and table description. In the report directory, specify the version to use.

```sh
fdl install finance/sales@1.0.0
fdl preview
```

Open the printed URL and run this query in the SQL editor to total sales for the reporting period.

```sql
SELECT sum(revenue) AS total_revenue FROM sales.main.monthly;
```

Stop the preview with Ctrl+C in the terminal. Commit [datapackage.lock](/spec/lock) alongside the SQL. To let others reproduce the total on another machine, finance keeps version `1.0.0` available. Each reader still needs access to the files.

## Review a correction

When finance publishes a correction as `1.0.1`, `fdl update` skips the dependency pinned to `1.0.0`. To check the impact, [switch versions with `--from`](/guides/dependencies) in a copy of the report.

```sh
fdl update sales --from finance/sales@1.0.1
fdl preview
```

Run the same SQL and compare the total with the original report. If you adopt the correction, commit the updated `datapackage.lock` with the report.
