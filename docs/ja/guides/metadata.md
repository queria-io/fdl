---
title: メタデータとカタログの作成
description: データセット・スキーマ・テーブル・列の説明を記述し、fdl check で検証して、fdl export で正規化済み Data Package 2.0 カタログを出力する手順を説明します。
---

FDL では、データセットの説明やテーブル定義をリポジトリ内のソースファイルとして管理します。コミット時やエクスポート時に、FDL がすべてのファイルを [v2 JSON Schema](/ja/reference/descriptions) で検証し、カタログ UI や外部ツールが読み取れる標準の [Data Package 2.0](https://datapackage.org/) マニフェストへ正規化します。

## ソースファイルの種類

データセットのリポジトリには、3 種類のメタデータファイルを置きます。

| ファイル | 記述する対象 | 必須のプロパティ |
| --- | --- | --- |
| `datapackage.json` | データセットのタイトル、説明、言語、ライセンス、出典、コントリビュータ、収録範囲、エンティティ、文書 | `name`（`id` は `fdl init` が生成） |
| `*.fdl.yml` または `*.fdl.md`（`schema:` を持つもの） | スキーマのタイトル、説明、キーワード、同義語、文書 | `schema` |
| `*.fdl.yml` または `*.fdl.md`（`table:` を持つもの） | テーブルのタイトル、説明、キー、列、メトリクス、リレーション、テーブル単位のライセンス・出典・収録範囲 | `table`（`<schema>.<table>`） |

`*.fdl.yml` と `*.fdl.md` はデータセットのディレクトリ内の好きな場所（例: `docs/` 配下）に置けます。`*.fdl.md` では先頭の `---` で囲んだフロントマターに YAML を書き、本文の Markdown にテーブルの解説を書きます。解説本文が不要な場合は `*.fdl.yml` に YAML だけを書きます。

## データセットのメタデータ（`datapackage.json`）

```json
{
  "$schema": "https://fdl.queria.io/schemas/v2/dataset.json",
  "id": "019a3c4e-0000-7000-8000-000000000001",
  "name": "city-shop-stats",
  "language": "ja",
  "title": {
    "ja": "市区町村別 店舗統計",
    "en": "City Shop Statistics"
  },
  "description": {
    "ja": "市区町村ごとの月次店舗数と売上合計。",
    "en": "Monthly retail store counts and sales totals by municipality."
  },
  "keywords": ["小売", "統計"],
  "synonyms": ["店舗統計"],
  "update_frequency": "monthly",
  "licenses": ["CC-BY-4.0"],
  "sources": [
    {
      "id": "example-bureau",
      "title": "サンプル統計局",
      "url": "https://stats.example.org/"
    }
  ],
  "contributors": [
    {
      "id": "alice",
      "title": "Alice",
      "roles": ["publisher", "custodian"]
    }
  ],
  "spatial_coverage": ["JP"],
  "temporal_coverage": { "start": "2020-04", "end": null },
  "entities": [
    {
      "name": "example.store",
      "title": "店舗"
    }
  ],
  "resources": []
}
```

`contributors[].roles` には ISO 19115-1（`CI_RoleCode`）の値（`publisher`、`author`、`custodian`、`originator`、`processor`、`contributor`、`owner` など）を指定します。

### 多言語の記述とガイドの翻訳

- 文字列をそのまま書くと、データセットの `language` の言語として扱われます。複数言語を書く場合は BCP 47 言語タグをキーにしたオブジェクト（`{ "ja": "…", "en": "…" }`）で書きます。
- `fdl commit` と `fdl export` は、既定言語の文字列を標準フィールド（`title`・`description`・`keywords`）に出力し、他の言語を `fdl:translations` へまとめ、対応言語一覧を `languages` に記録します。
- `README.md` や `*.fdl.md` の本文を翻訳する場合は、`.md` の直前に言語タグを付けたファイルを同じディレクトリに置きます（例: `README.en.md`、`docs/sales.fdl.en.md`）。翻訳ファイル `*.fdl.<lang>.md` にはフロントマターを書かず、本文の Markdown だけを書きます。

### ライセンス

FDL は、よく使われるオープンデータ・ソフトウェアのライセンス 29 件（`CC-BY-4.0`、`CC0-1.0`、`Apache-2.0`、`ODbL-1.0`、`JP-PDL-1.0`、`CC-BY-2.1-JP` など）の定義を内蔵しています。内蔵定義にある識別子を文字列で書くと、利用条件（`commercial_use`、`share_alike`、`attribution_required`）と公式 URL が自動で補完されます。

```json
{ "licenses": ["CC-BY-4.0"] }
```

`MIT` のように内蔵 29 件の一覧に無い識別子を文字列で書くと、出力は `{"name": "MIT"}` のみになり、URL と利用条件は補われません。独自の利用規約や一覧に無いライセンスで URL や利用条件を示したい場合は、オブジェクトで書きます。

```json
{
  "licenses": [
    {
      "id": "city-open-terms",
      "title": "サンプル市オープンデータ利用規約",
      "url": "https://example.org/open-data-terms",
      "commercial_use": true,
      "share_alike": false,
      "attribution_required": true
    }
  ]
}
```

テーブルファイルに `licenses` を書くと、そのテーブルについてはデータセット全体のライセンスを上書きします。

## テーブル・列・キー・メトリクスの記述

`*.fdl.md`（または `*.fdl.yml`）に、1 つのテーブル（`<schema>.<table>`）のキー、列、集計メトリクス、エンティティ間のリレーションを記述します。

```markdown
---
$schema: https://fdl.queria.io/schemas/v2/table.json
table: main.sales
title:
  ja: 月次売上
  en: Monthly sales
description: 店舗・市区町村ごとの月次売上合計。
keywords: [売上, 小売]
primary_key: [month, store_id]
unique_keys:
  - [invoice_batch_id]
foreign_keys:
  - fields: [store_id]
    reference:
      resource: main.stores
      fields: [store_id]
columns:
  - name: month
    title: 対象月
    description: 集計対象月の初日。
    role: time
    granularity: month
  - name: store_id
    title: 店舗 ID
    entity: example.store
  - name: city_code
    title: 市区町村コード
    entity: example.city
  - name: amount
    title: 売上金額（円）
    description: 税込の合計売上金額。
    role: measure
    unit: JPY
    aggregate: sum
metrics:
  - name: total_sales
    agg: sum
    expr: amount
    description: 月次売上金額の合計（円）。
relations:
  - subject: store_id
    property: areaServed
    object: city_code
---
各行は、1 つの店舗における 1 か月分の確定済み取引を集計した値です。

キャンセル済みの注文は集計前に除外しています。
```

上の `foreign_keys` が参照する `main.stores(store_id)` には、一致する `primary_key`（または `unique_keys`）が必要です。`docs/stores.fdl.yml` として次のように定義します。

```yaml
$schema: https://fdl.queria.io/schemas/v2/table.json
table: main.stores
title: 店舗
primary_key: [store_id]
columns:
  - name: store_id
    title: 店舗 ID
    entity: example.store
  - name: name
    title: 店舗名
```

### カタログ UI と検索のための列属性

- **`role`**: 列の役割を `entity`・`time`・`category`・`measure` から 1 つ指定します。`entity` のように、ほかの項目から役割が決まる場合は省略できます。詳しくは[列の役割](/ja/guides/publishing#列の役割)を参照してください。
- **`entity`**: `example.store` のように、値が何を識別するかを表す名前を指定します。同じ `entity` を持つ列は、別のテーブルやデータセットの列とも結合できます。独自の識別子は `datapackage.json` の `entities` で定義し、ほかのデータセットの識別子は [`fdl:definitions`](/ja/guides/upstreams#ほかのデータセットの識別子定義を使う) で参照します。
- **`granularity`**: `time` の列の時間粒度（`nanosecond` から `year` まで）を指定します。
- **`unit`** と **`aggregate`**: `measure` の列について、値の単位と集計方法を指定します。
- **`asset: true`**: 添付アセット（`assets/` 配下）の小文字 SHA-256 を格納する列であることを示します。詳しくは[ジオメトリ列とファイルを参照する列](/ja/guides/geometry-and-assets)を参照してください。
- **`hidden: true`**（テーブル単位）または **`"fdl:undescribed": "hidden"`**（`datapackage.json`）: 中間テーブルなどをカタログ一覧から隠しつつ、SQL からは引き続き参照できる状態にします。

### ツール固有の拡張（`annotations` と名前空間付きキー）

タイプミスを `fdl check` で検出するため、ソースファイルでは未定義のキーをエラーにします。外部ツール向けの独自項目を載せる場合は、ツール名をキーにした `annotations` オブジェクトか、`fdl:` 以外の名前空間付きキー（`<ns>:<key>`）を使います。

```yaml
annotations:
  portal:
    featured: true
```

## 公開前の検証（`fdl check`）

説明ファイルやテーブルを編集したら `fdl check` を実行して検証します。

```sh
fdl check
```

`fdl check` は次の項目を検証します。

- `datapackage.json`・各 `*.fdl.yml` / `*.fdl.md`・`fdl-lock.json` の JSON Schema 適合性
- 取り込んだテーブルや DuckLake カタログのテーブル・列名との一致
- 主キー・一意キー・外部キーの定義
- `entities` のレジスタ列と `relations` の参照整合性
- `README.md`・`*.fdl.md` 内のリンク先と添付文書ファイルの存在

エラーがあると `fdl check` は失敗し、`fdl commit` と `fdl publish` も停止します。警告（公開テーブルにライセンスが無い場合など）は表示されますが処理は止まりません。

## メタデータの単体エクスポート（`fdl export`）

FDL 本体は特定の HTML テンプレートを持たず、正規化した Data Package 2.0 JSON（およびアセット一式）を `fdl export` で出力します。静的サイトジェネレーターやデータポータルはこの出力を読み込んでカタログページを生成します。

```sh
# 手元のプロジェクトを検証し、正規化済み Data Package 2.0 JSON を標準出力へ出す
fdl export

# 正規化済みメタデータをファイルへ保存する
fdl export -o catalog-manifest.json

# データファイルを作る前に、説明ファイルだけで検証・出力する
fdl export --meta-only -o catalog-manifest.json

# 公開先と同じ構造のバンドル（datapackage.json + assets/<sha256>）を出力する
fdl export --out-dir dist-catalog

# 公開済みホストから指定バージョンを取得し、ハッシュ検証して出力する
fdl export --from https://data.example.org/shop/ 1.2.0 -o shop-1.2.0.json
```

### カタログ生成を切り離した運用フロー

1. `datapackage.json`・`README.md`・`*.fdl.md` / `*.fdl.yml` を Git で管理します（dbt を使う場合は `fdl config dbt target/manifest.json` でモデル説明を取り込めます）。
2. Pull Request の CI で `fdl check` を実行します。データファイルを定期実行ジョブでのみ生成する場合は `fdl export --meta-only` でメタデータ単体の整合性を確認します。
3. ローカルでカタログ表示を確認したい場合は `fdl export --out-dir preview/` の出力を静的サイトジェネレーターへ渡し、本番環境では同じ読み取り処理をそのまま公開済み HTTPS ホスト（`datapackage.json` → `datapackage-<commit>.json`）へ向けます。

ソース形式からマニフェスト形式への変換規則の全体は[メタデータとエクスポート](/ja/spec/metadata)を、各 JSON Schema の URL は[説明ファイルの JSON Schema](/ja/reference/descriptions)を参照してください。
