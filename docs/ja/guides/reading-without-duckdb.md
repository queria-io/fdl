---
title: DuckDB を使わずに読む
description: tables.json を使い、表の Parquet ファイルを JavaScript で読む方法。Workers・ブラウザ・Node で動きます。
---

Cloudflare Worker や Web ページのように DuckDB を動かせない読み手も、バージョンを読めます。`tables.json` に表ごとのデータファイルが並んでいるので、Parquet ファイルを範囲指定で読めば済みます。JavaScript では [`@queria-io/fdl`](https://www.npmjs.com/package/@queria-io/fdl) がこれを行います。

```bash
npm install @queria-io/fdl@0.32
```

0.32 を入れてください。0.33 以降は FDL 2 で公開したデータセットだけを読み、このサイトで説明している配置は読めません。

```ts
import { httpStore, open, openParquet, readWhere, tableFiles } from "@queria-io/fdl";

const store = httpStore("https://data.example.org/towns/");
const version = await open(store); // HEAD、ブランチ、タグ、バージョン ID
const [file] = tableFiles(version, "main.towns") ?? [];
const rows = await readWhere(await openParquet(store, file), "town_code", "131016");
```

`readWhere` は、min/max にその値が入りうる行グループだけを読みます。読むときの列で並べた表なら、小さな読み取り数回で済みます。

## 読めるもの

[読み方](/ja/spec/reading)の手順にメタデータの手前まで従い、メタデータの代わりに `tables.json` を読みます。

- 削除した行は返さず、改名した列は新しい名前で読みます（[tables.json](/ja/spec/versions#tablesjson) を参照）
- `expired.json` のあるバージョンは断ります

## 置き場

| 置き場 | 読む先 |
| --- | --- |
| `httpStore(root)` | URL（`Range` リクエスト） |
| `r2Store(bucket, prefix)` | Cloudflare Worker の R2 バインディング |
| `@queria-io/fdl/node` の `fileStore(dir)` | 手元のフォルダ |

ref は動くので、開いたバージョンを覚えておくのは数分までにしてください。データファイルは変わらないので、Parquet のフッターはずっとキャッシュしてかまいません。
