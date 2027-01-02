---
title: Read with JavaScript
description: Query a fixed release from Node.js or a browser.
---

Count days in version 1.2.1 of a public calendar. Resolve the release once with the CLI and save the result as `release.json`. Pass that file to the JavaScript application. This example uses Node.js 24.

```sh
fdl url --from queria/calendar 1.2.1 > release.json
npm install @queria-io/fdl@0.40.0
```

Save the following as `count.mjs`.

```js
import { readFile } from "node:fs/promises";
import { connectCatalog } from "@queria-io/fdl";

const { catalog } = JSON.parse(await readFile("release.json", "utf8"));
const db = await connectCatalog(catalog);
const result = await db.query('SELECT count(*) AS n FROM "calendar.day"');
console.log(await result.toArray());
```

```sh
node count.mjs
```

Expect `[ { n: 26663 } ]`. For a single package, quote the entire `"schema.table"` identifier. Packages without tables have no `catalog`.

## Use in a browser

Include a public `release.json` in the build. Remove the `node:fs/promises` import and replace the file read with this code.

```js
const response = await fetch("/release.json");
if (!response.ok) throw new Error(String(response.status));
const { catalog } = await response.json();
```

Bundle the SDK with the application. For cross-origin reads, the host must allow CORS and byte ranges.

## Release checks

SDK 0.40.0 cannot resolve a mixed index of legacy and modern releases. `connectCatalog` opens the fixed URL directly and does not recheck withdrawals, expiration or the manifest hash. Use trusted hosts and check that `fdl url` succeeds on each build. Keep credentials out of browser bundles.

## Query with Icebird

In browsers, Cloudflare Workers, or Node.js, use an Iceberg library such as [Icebird](https://github.com/hyparam/icebird):

```js
import { collect, icebergQuery, restCatalogConnect } from "icebird";

// Use the catalog URL from fdl url for a package with main.sales.
const catalog = await restCatalogConnect({ url: "<catalog>" });
const rows = await collect(
  await icebergQuery({ catalog, query: 'SELECT * FROM "main.sales" LIMIT 10' }),
);
console.log(rows);
```

Icebird returns decimals as JavaScript numbers, which hold about 15 digits.
