---
title: Pin and update dependencies
description: Use aliases to choose which versions to keep and which to update.
---

Datasets you add with `fdl install` are dependencies. FDL records the selected version and source in [datapackage.lock](/spec/lock). Your analysis keeps using that version when the publisher releases an update.

## Update all dependencies or just one

Use the same sales dataset for a monthly report and daily analysis. In an empty directory, pin `monthly` to `1.0.0` and omit the version for `daily`.

```sh
fdl install example/coffee_shop@1.0.0 --as monthly
fdl install example/coffee_shop --as daily
fdl install example/coffee_costs
```

FDL tracks updates separately for each alias. Only registry installs without an explicit version qualify for regular updates.

| Command | Eligible dependencies |
| --- | --- |
| `fdl update` | `daily` and `coffee_costs` |
| `fdl update daily` | Only `daily` |
| `fdl update monthly` | None. FDL skips pinned versions. |

Updates use the publisher’s default release in the original registry. If the default for `coffee_shop` changes to `1.0.1`, running `fdl update daily` moves `daily` to `1.0.1` while `monthly` stays at `1.0.0`.

If verification fails for any dependency during a bulk update, FDL leaves the entire `datapackage.lock` unchanged.

## Change a pinned version

Use `--from` to switch the monthly report to the corrected release. Your SQL can still use `monthly.main.sales`.

```sh
fdl update monthly --from example/coffee_shop@1.0.1
```

This pins `monthly` to `1.0.1`. To remove the pin, omit the version. The command selects the current default and makes `monthly` eligible for future updates.

```sh
fdl update monthly --from example/coffee_shop
```

## Switch releases installed by URL or local path

An HTTPS URL or local path also pins a release. Pass another release’s `datapackage.json` to `--from` to switch versions.

In this separate example, compare query results before and after a postal code correction. Start in the parent directory of `releases/` from [Distribute a release](/guides/share). If you are in `places/`, run `cd ..` first.

### Check version 1.0.0

```sh
mkdir report
cd report
fdl install ../releases/places/versions/1.0.0/datapackage.json --as geo
fdl preview
```

Open the printed URL and run this query in the SQL editor.

```sql
SELECT town FROM geo.main.places WHERE postal_code = '0012345' ORDER BY town;
```

The result contains `East` and `West`. Press Ctrl+C in the terminal to stop the preview.

### Prepare the correction as the publisher

If you already have release `1.0.1`, put it in `../releases/places/versions/1.0.1/` alongside the first release and skip to the next section.

To prepare the correction yourself, change `0012345,West` to `0012346,West` in `../places/data/places.csv`. Run these commands from `report/`.

```sh
cd ../places
fdl build
fdl tag 1.0.1
fdl publish ../releases/places --tag 1.0.1
cd ../report
```

### Apply the correction as a reader

Publishing `1.0.1` leaves `geo` in `report/` pinned to `1.0.0`. Switch releases explicitly.

```sh
fdl update geo --from ../releases/places/versions/1.0.1/datapackage.json
fdl preview
```

Run the same query. Only `East` remains. Stop the preview with Ctrl+C and review the changes to `datapackage.lock`.

Keep `datapackage.lock` with your SQL. Exclude `.fdl/`, which holds verified local files, from version control. Retain the source releases so you can use the same versions in another environment.

### Return to the earlier release

```sh
fdl update geo --from ../releases/places/versions/1.0.0/datapackage.json
```

Stay in `report/` for the next guide, [Join datasets](/guides/join).
