---
title: Reading without DuckDB
description: Reading a table's Parquet files from JavaScript with tables.json, in Workers, browsers and Node.
---

A reader that cannot run DuckDB, such as a Cloudflare Worker or a web page, can still read a version: `tables.json` lists each table's data files, and the Parquet files can be read by range. [`@queria-io/fdl`](https://www.npmjs.com/package/@queria-io/fdl) does this in JavaScript.

```bash
npm install @queria-io/fdl@0.32
```

Install 0.32. Version 0.33 and later read only datasets published with FDL 2, not the layout these pages describe.

```ts
import { httpStore, open, openParquet, readWhere, tableFiles } from "@queria-io/fdl";

const store = httpStore("https://data.example.org/towns/");
const version = await open(store); // HEAD, a branch, a tag or a version ID
const [file] = tableFiles(version, "main.towns") ?? [];
const rows = await readWhere(await openParquet(store, file), "town_code", "131016");
```

`readWhere` reads only the row groups whose min/max can hold the value, so a table sorted by the column it is read by costs a few small requests.

## What it can read

It follows [Reading](/spec/reading) up to the metadata and then reads `tables.json` in its place:

- Deleted rows are left out, and a renamed column is read under its new name (see [tables.json](/spec/versions#tablesjson))
- A version with `expired.json` is refused

## Stores

| Store | Reads from |
| --- | --- |
| `httpStore(root)` | A URL, with `Range` requests |
| `r2Store(bucket, prefix)` | An R2 binding in a Cloudflare Worker |
| `fileStore(dir)` from `@queria-io/fdl/node` | A local folder |

Refs move, so keep the version a reader opened for a few minutes at most. Data files never change, so their Parquet footers can be cached forever.
