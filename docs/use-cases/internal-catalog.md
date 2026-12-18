---
title: Internal data catalog
---

A finance team publishes monthly sales totals. Each reporting team chooses when to adopt a correction without changing the figures in an earlier report.

## Pin the reporting period

1. Restrict access to the descriptor, tables and statistics on the internal host. Check that a user without access cannot fetch a data file directly.
2. Configure the [internal registry](/reference/configuration) for the finance team before using its dataset name. The finance team runs `fdl publish @finance/sales --tag 1.0.0` and checks the listing in the internal catalog after deployment.
3. Install the selected release in the reporting project and commit [the lockfile](/spec/lock) with the report SQL.

```sh
fdl install @finance/sales@1.0.0 --as sales
fdl preview
```

Open the printed URL and run this query in the SQL editor. Stop the preview with Ctrl+C in the terminal when you finish.

```sql
SELECT sum(revenue) FROM sales.main.monthly;
```

## Review a correction

Reproduce the original total from a second authorized workstation. Then [update the dependency](/guides/dependencies) in a separate copy of the report. Restart `fdl preview`, repeat the query and review the change in totals alongside the lockfile diff.

A lockfile identifies the release. Each reader still needs access to its files.
