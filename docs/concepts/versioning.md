---
title: Versioning
---

A commit saves a dataset under an ID. Changing data, descriptions, profiles or indexes requires a new commit.

A tag names a commit with a version. A release is a distribution copy of a tagged commit. Storage permissions control access.

## Work on a branch

`fdl branch update-facilities` creates a branch at the current commit and switches to it. Return with `fdl switch main` and integrate changes with `fdl merge update-facilities`.

FDL stops if dataset histories diverge. It cannot reconcile independent row edits. A [registry repository](/concepts/registries) can merge changes to different datasets by comparing their listings.

A dataset tag selects the contents of a release. The registry’s `main` branch determines which releases to distribute.

## Distribute a reviewed commit

An editor builds a municipal facilities directory and sends the printed commit ID to the reviewer. Assume the ID is `a1b2c3`.

Set up a private repository accessible only to team members allowed to read the development history. `fdl push` shares earlier commits too.

```sh
fdl build
fdl push ../private/facilities
```

The reviewer clones the repository once and checks the specified ID.

```sh
fdl clone --repository ../private/facilities review
cd review
fdl preview --commit a1b2c3
```

Record the ID with the approval. For subsequent reviews run `fdl pull` in `review/`. It stops if local and remote histories have diverged.

After approval, the publisher returns to the original project, tags the reviewed ID and [transfers the release](/guides/share).

```sh
fdl tag 2026-12 --commit a1b2c3
fdl publish ../releases/facilities --tag 2026-12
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

After an order correction ships in `coffee_shop` version `1.0.1`, the monthly report still uses `1.0.0` until you [update the dependency](/guides/dependencies). The SQL can still refer to `coffee_shop.main.sales`. Track [datapackage.lock](/spec/lock) with the report.

If the original release becomes unavailable, FDL reports an error when it cannot retrieve the pinned files. It never silently substitutes the corrected release. A lockfile records what to read. Keeping the data available requires retaining the release itself.
