---
title: Read with JavaScript
description: Query a fixed release from Node.js or a browser.
---

Count the days in release 1.2.1 of a public calendar using Node.js 24. The SDK resolves the package name, so you can run this example without the CLI.

```sh
npm install @queria-io/fdl@0.41.0
```

Save the following as `count.mjs` and run `node count.mjs`.

```js
import { connect } from "@queria-io/fdl";

const db = await connect("queria/calendar@1.2.1");
const result = await db.query('SELECT count(*) AS n FROM "calendar.day"');
console.log(await result.toArray());
```

Expect `[ { n: 26663 } ]`. For a single package, quote the entire `"schema.table"` identifier.

## Use your own registry

Queria is the default registry. If you serve `demo/shop` at `https://data.example.org/packages/demo/shop/`, pass the registry root as the second argument. Replace the example URL with your own.

```js
import { connect } from "@queria-io/fdl";

const db = await connect("demo/shop@1.0.0", {
  registry: "https://data.example.org/packages/",
});
const result = await db.query('SELECT sum(amount) AS total FROM "main.sales"');
console.log(await result.toArray());
```

An explicit dataset URL or a locked dependency keeps its original host. In a browser, bundle the SDK with the application. The host must allow cross-origin requests and byte ranges. Keep credentials out of browser bundles.

## Open a fixed catalog URL

SDK 0.41.0 can resolve an index containing both legacy and modern releases. If you still use 0.40.0 with a mixed index, run the CLI during each build to resolve the release.

```sh
fdl url --from queria/calendar 1.2.1 > release.json
```

```js
import { readFile } from "node:fs/promises";
import { connectCatalog } from "@queria-io/fdl";

const { catalog } = JSON.parse(await readFile("release.json", "utf8"));
const db = await connectCatalog(catalog);
const result = await db.query('SELECT count(*) AS n FROM "calendar.day"');
console.log(await result.toArray());
```

Packages without tables have no `catalog`. Use trusted hosts. `connectCatalog` opens the URL directly and does not recheck withdrawals, expiration or the manifest hash.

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
