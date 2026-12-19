---
title: Versioning
---

Save your work in commits as you go. Choose a version when you decide which commit to distribute.

| Command | Result |
| --- | --- |
| `fdl build` | Validates the data and descriptions and saves a local commit. |
| `fdl tag 1.0.0` | Names the current commit `1.0.0`. |
| `fdl publish ../releases/coffee_shop --tag 1.0.0` | Writes the tagged commit to the destination as a release. |

Omit `version` from the project’s [datapackage.json](/reference/project). Tagging leaves `dist/datapackage.json` unchanged. The release descriptor includes `"version": "1.0.0"`.

Run `fdl log` to see commit IDs and tags. You cannot move a tag to another commit.

## Work on a branch

`fdl branch update-facilities` creates a branch at the current commit and switches to it. Return with `fdl switch main` and integrate changes with `fdl merge update-facilities`.

FDL stops if dataset histories diverge. It cannot reconcile independent row edits. A [registry repository](/concepts/registries) can merge changes to different datasets by comparing their listings.

## Distribute a reviewed commit

On `main`, an editor builds a municipal facilities directory and sends the printed commit ID to the reviewer. Assume the ID is `a1b2c3`.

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

Press Ctrl+C to exit the preview and record the ID with the approval. For subsequent reviews run `fdl pull` in `review/`. It stops if local and remote histories have diverged.

For work on a branch such as `update-facilities`, the editor pushes that branch and the reviewer runs `fdl pull --branch update-facilities` before previewing the commit.

After approval, the publisher returns to the original project, tags the reviewed ID and [transfers the release](/guides/share).

```sh
fdl tag 2026-12 --commit a1b2c3
fdl publish ../releases/facilities --tag 2026-12
```

Even if the editor makes more commits, `2026-12` still points to `a1b2c3`. Review corrections under a new ID and assign a new tag.

## Restore an earlier state

Use `fdl preview --commit ID` to inspect a commit. To resume work from it, find its ID with `fdl log` and restore it to your workspace.

```sh
fdl restore a1b2c3
fdl diff
```

`fdl restore` stops if you have unsaved changes. It restores data, descriptions, profiles and indexes, leaving source files, configuration and history intact. Review the changes and run `fdl commit` to save the restored state.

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

`fdl install` records the selected version and its location in [datapackage.lock](/spec/lock). Publishing a new release leaves the installed version unchanged.

```sh
fdl install example/coffee_shop
fdl install example/coffee_shop@1.0.0 --as baseline
```

`fdl update coffee_shop` updates only `coffee_shop` to the registry default. Run `fdl update` to update all eligible dependencies. Both commands leave `baseline` at `1.0.0`.

Explicit versions, URLs and local paths stay pinned even when you specify their alias. To change a pin, [select a new source](/guides/dependencies).

```sh
fdl update baseline --from example/coffee_shop@1.0.1
```

The lockfile contains no data. Keep the release available to reproduce an analysis. If FDL cannot retrieve it, it stops without substituting another version.
