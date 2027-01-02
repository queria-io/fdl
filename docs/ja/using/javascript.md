---
title: JavaScript で読む
description: 固定版の URL を取得し、Node.js やブラウザで SQL を実行します。
---

公開カレンダーの 1.2.1 を使い、日数を数えます。まず CLI で使いたい版を一度だけ確認し、結果を `release.json` に保存します。JavaScript アプリにはこのファイルを渡します。実行環境は Node.js 24 です。

```sh
fdl url --from queria/calendar 1.2.1 > release.json
npm install @queria-io/fdl@0.40.0
```

次を `count.mjs` に保存してください。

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

結果は `[ { n: 26663 } ]` です。単一のパッケージに接続した場合は `"スキーマ名.表名"` 全体を二重引用符で囲みます。表のないパッケージには `catalog` がありません。

## ブラウザで使う

ビルド時に公開可能な `release.json` を用意し、上の例のファイル読み込みを次のコードに置き換えます。先頭の `node:fs/promises` の import は削除します。

```js
const response = await fetch("/release.json");
if (!response.ok) throw new Error(String(response.status));
const { catalog } = await response.json();
```

SDK をアプリと一緒にバンドルしてください。別のオリジンにデータがある場合は、配信元で CORS とバイト範囲の読み取りを許可します。

## 版を固定するときの注意

SDK 0.40.0 は新旧の版が混在する一覧を解決できません。`connectCatalog` は指定された固定 URL に直接接続し、取下げや失効、目録のハッシュを再確認しません。信頼できる公開先を使い、ビルドごとに `fdl url` の成功を確認してください。認証情報をブラウザに配布しないでください。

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
