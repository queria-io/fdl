---
title: Versioning
---

A commit saves the current dataset under a unique ID. A release makes a selected commit available to readers under a version number. You can make several commits before publishing a release.

## Publish the reviewed commit

Consider a municipality publishing a directory of public facilities.

1. An editor runs [`fdl build`](/concepts/storage). A successful build creates a commit. Assume its ID is `a1b2c3`.
2. A reviewer runs `fdl preview --commit a1b2c3` in the internal review environment and checks the tables and descriptions.
3. After approval, the publisher runs `fdl push ../releases/facilities --commit a1b2c3` to [save the files](/guides/share) and makes them available to readers.

New commits during review leave the selected commit unchanged. If the data needs corrections, review the new commit separately.

Keep unpublished files private. Record the commit ID with the approval and restrict write access to the publication destination to publishers. Your organization manages approvals outside FDL.

## Publish a correction

The `version` in [datapackage.json](/reference/project) identifies the intended release. Multiple unpublished commits can share that version. To add a missing order after publishing `coffee_shop` version `1.0.0`, change `version` to `1.0.1` and rebuild. Keep all files referenced by `1.0.0` to reproduce the original report.

## Choose when to update

The report stays on `1.0.0` until its author explicitly [updates the dependency](/guides/dependencies). The SQL can keep using `cafe.main.sales`. The selected version lives in [datapackage.lock](/spec/lock), which belongs in version control with the report.

If the original release becomes unavailable, FDL reports an error when it cannot retrieve the pinned files. It never silently substitutes the corrected release. A lockfile records what to read. Keeping the data available requires retaining the release itself.
