---
title: 表と列に説明を付ける
description: データセット・スキーマ・テーブル・列の説明を記述し、fdl check で検証して、fdl export で目録を出力する手順を説明します。
---

[CSV から取り込んだ表](/ja/creating/import)は、説明がなくても SQL で読めます。金額の意味を利用者に伝えるため、パッケージのフォルダに `sales.fdl.yml` を作ってみましょう。

```yaml
table: main.sales
columns:
  - name: amount
    description: 税込みの売上合計。
```

```sh
fdl check
```

一覧に `main.sales` が表示され、説明済みの列が 1 件あることを確認します。列名を間違えると検査が失敗します。ライセンスがない場合は警告が出ます。以下では別の例として、2 つの表を持つパッケージを使います。自分のパッケージに説明を加えるときは `fdl init` が生成した `id` と既存の `name` を残してください。

## ソースファイルの種類

データセットのリポジトリには、3 種類のメタデータファイルを置きます。

| ファイル | 記述する対象 | 必須のプロパティ |
| --- | --- | --- |
| `datapackage.json` | データセットのタイトル、説明、言語、ライセンス、出典、コントリビュータ、収録範囲、文書 | `name` と `id`（`id` は `fdl init` が生成） |
| `*.fdl.yml` または `*.fdl.md`（`schema:` を持つもの） | スキーマのタイトル、説明、キーワード、同義語、文書 | `schema` |
| `*.fdl.yml` または `*.fdl.md`（`table:` を持つもの） | テーブルのタイトル、説明、キー、列、テーブル単位のライセンス・出典・収録範囲 | `table`（`<schema>.<table>`） |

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

### 範囲

データが対象とする場所と期間を、`datapackage.json` かテーブルの説明に書きます。

```json
{
  "spatial_coverage": ["JP"],
  "temporal_coverage": { "start": "2020-04", "end": null }
}
```

`spatial_coverage` はコードのリストです。

- 国は ISO 3166-1 alpha-2 のコードで書きます（`JP`）
- 国の行政区画は ISO 3166-2 のコードで書きます（`JP-13`）
- 日本の地方公共団体は 6 桁のコードで書きます（`131016`）
- 地理上の地域は UN M49 のコードで書きます（世界は `001`、ヨーロッパは `150`）
- 欧州連合は `EU` と書きます

これらのどれでもない集まりは、含まれる国を並べます。`temporal_coverage` には、年、月、日のいずれかを書きます。データの更新が続いている間は、`end` を空にします。

## テーブル・列・キーの記述

`*.fdl.md`（または `*.fdl.yml`）に、1 つのテーブル（`<schema>.<table>`）のキー、列、列のクラス URI を記述します。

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
  - name: store_id
    title: 店舗 ID
    rdfType: https://schema.org/Store
  - name: city_code
    title: 市区町村コード
    rdfType: https://schema.org/City
  - name: amount
    title: 売上金額（円）
    description: 税込の合計売上金額。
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
    rdfType: https://schema.org/Store
  - name: name
    title: 店舗名
```

### 列の説明

- 列の `rdfType` には、値が表す対象の [RDF クラスの絶対 URI](https://datapackage.org/standard/table-schema/#rdftype) を指定できます。FDL は URI の形式を確認し、そのまま目録に保存します。URI への通信は行いません。クラスが同じでもコードの形式や基準日が違うことがあります。結合にはキーと値の確認が必要です。
- `asset: true` 添付アセット（`assets/` 配下）の小文字 SHA-256 を格納する列であることを示します。詳しくは[ジオメトリ列とファイルを参照する列](/ja/creating/resources)を参照してください。

指標や集計式は、分析ツールのモデルファイルを `resources` に追加して表と一緒に配布できます。FDL はこのファイルの内容を解釈しません。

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
- 依存宣言とロックの一致。公開先との照合には `fdl install --frozen` を使います。
- 取り込んだテーブルや DuckLake カタログのテーブル・列名との一致
- 主キー・一意キー・外部キーの定義
- `README.md`・`*.fdl.md` 内のリンク先と添付文書ファイルの存在

エラーがあると `fdl check` は失敗し、`fdl commit` と `fdl publish` も停止します。警告（公開テーブルにライセンスが無い場合など）は表示されますが処理は止まりません。

## メタデータの単体エクスポート（`fdl export`）

FDL 本体は特定の HTML テンプレートを持たず、正規化した FDL JSON（およびアセット一式）を `fdl export` で出力します。静的サイトジェネレーターやデータポータルはこの出力を読み込んでカタログページを生成します。

```sh
# 手元のプロジェクトを検証し、正規化済み FDL JSON を標準出力へ出す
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

1. `datapackage.json`・`README.md`・`*.fdl.md` / `*.fdl.yml` を Git で管理します。
2. Pull Request の CI で `fdl check` を実行します。データファイルを定期実行ジョブでのみ生成する場合は `fdl export --meta-only` でメタデータ単体の整合性を確認します。
3. ローカルでカタログ表示を確認したい場合は `fdl export --out-dir preview/` の出力を静的サイトジェネレーターへ渡し、本番環境では同じ読み取り処理をそのまま公開済み HTTPS ホスト（`datapackage.json` → `datapackage-<commit>.json`）へ向けます。

ソース形式からマニフェスト形式への変換規則の全体は[メタデータとエクスポート](/ja/spec/metadata)を、各 JSON Schema の URL は[説明ファイルの JSON Schema](/ja/reference/descriptions)を参照してください。
