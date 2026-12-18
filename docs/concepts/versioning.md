---
title: Versioning
---

A commit saves a dataset under an ID. Changing data, descriptions, profiles or indexes requires a new commit.

A tag names a commit with a version. A release is a distribution copy of a tagged commit. Storage permissions control access.

## Distribute a reviewed commit

An editor builds a municipal facilities directory and sends the printed commit ID to the reviewer. Assume the ID is `a1b2c3`.

```sh
fdl build
fdl preview --commit a1b2c3
```

The reviewer opens that ID in an environment with access to the same history and records it with the approval. To share just the selected commit, use `fdl push ../private/facilities --commit a1b2c3`. Restrict access to the destination first.

After approval, the publisher tags the reviewed ID and [transfers the release](/guides/share).

```sh
fdl tag 2026-12 --commit a1b2c3
fdl push ../releases/facilities --tag 2026-12
```

Even if the editor makes more commits, `2026-12` still points to `a1b2c3`. Review corrections under a new ID and assign a new tag.

## Add profiles later

```sh
fdl build --no-profile
fdl tag 1.0.0
fdl profile
fdl commit -m "Add profiles"
fdl tag 1.0.1
```

`fdl profile` generates statistics in the workspace. `fdl commit` reuses unchanged data files and saves a new commit with profiles. Version `1.0.0` remains unchanged. Use `fdl index` and `fdl commit` to add configured indexes the same way.

## Choose when to update

After an order correction ships in `coffee_shop` version `1.0.1`, the monthly report still uses `1.0.0` until you [update the dependency](/guides/dependencies). The SQL can still refer to `cafe.main.sales`. Track [datapackage.lock](/spec/lock) with the report.

If the original release becomes unavailable, FDL reports an error when it cannot retrieve the pinned files. It never silently substitutes the corrected release. A lockfile records what to read. Keeping the data available requires retaining the release itself.
