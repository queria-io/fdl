---
title: JavaScript で読む
description: 固定版の URL を取得し、Node.js やブラウザで SQL を実行します。
---

Node.js 24 で公開カレンダーの 1.2.1 に含まれる日数を数えます。SDK がパッケージ名から公開先を解決するので、CLI は不要です。

```sh
npm install @queria-io/fdl@0.41.0
```

次のコードを `count.mjs` に保存し、`node count.mjs` を実行します。

```js
import { connect } from "@queria-io/fdl";

const db = await connect("queria/calendar@1.2.1");
const result = await db.query('SELECT count(*) AS n FROM "calendar.day"');
console.log(await result.toArray());
```

結果は `[ { n: 26663 } ]` です。単一のパッケージに接続した場合は `"スキーマ名.表名"` 全体を二重引用符で囲みます。

## 独自のレジストリを使う

既定のレジストリは Queria です。`demo/shop` を `https://data.example.org/packages/demo/shop/` で配信する場合、第2引数でレジストリの基点を指定します。URL は実際の配信先に置き換えてください。

```js
import { connect } from "@queria-io/fdl";

const db = await connect("demo/shop@1.0.0", {
  registry: "https://data.example.org/packages/",
});
const result = await db.query('SELECT sum(amount) AS total FROM "main.sales"');
console.log(await result.toArray());
```

データセットの URL を直接指定した場合やロック済みの依存先には、元の URL を使います。ブラウザでは SDK をアプリと一緒にバンドルし、配信元で CORS とバイト範囲の読み取りを許可します。認証情報はブラウザに配布しないでください。

## 固定したカタログ URL で読む

SDK 0.41.0 は新旧の版が混在する一覧を解決できます。0.40.0 で混在する一覧を使う場合は、ビルドのたびに CLI で版を解決してください。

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

表のないパッケージには `catalog` がありません。`connectCatalog` は指定された URL に直接接続し、取下げや失効、目録のハッシュを再確認しません。信頼できる公開先を使ってください。

## Icebird で直接読む

ブラウザ、Cloudflare Workers、Node.js では、[Icebird](https://github.com/hyparam/icebird) のような Iceberg のライブラリを使います。

```js
import { collect, icebergQuery, restCatalogConnect } from "icebird";

// main.sales があるパッケージで fdl url が返す catalog の URL を使います。
const catalog = await restCatalogConnect({ url: "<catalog>" });
const rows = await collect(
  await icebergQuery({ catalog, query: 'SELECT * FROM "main.sales" LIMIT 10' }),
);
console.log(rows);
```

Icebird は DECIMAL を JavaScript の数値で返すため、正確に表せるのは 15 桁程度までです。
