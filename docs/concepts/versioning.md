---
title: Versioning
---

Suppose a coffee shop discovers a missing order after publishing `1.0.0`. A monthly report already uses that version. How can the shop correct its figures while keeping the report reproducible?

## Publish a correction

The publisher fixes the orders, changes `version` in the project’s [datapackage.json](/reference/project) to `1.0.1`, then rebuilds and [publishes to a new location](/guides/share). Both versions keep their own tables and descriptions. Retain all files referenced by either version, including shared files.

## Choose when to update

The report stays on `1.0.0` until its author explicitly [updates the dependency](/guides/dependencies). The SQL can keep using `cafe.main.sales`. The selected version lives in [datapackage.lock](/spec/lock), which belongs in version control with the report.

If the original release becomes unavailable, FDL reports an error when it cannot retrieve the pinned files. It never silently substitutes the corrected release. A lockfile records what to read. Keeping the data available requires retaining the release itself.
