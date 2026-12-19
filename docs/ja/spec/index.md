---
title: データセットの配布形式
---

リリースを読むには、まず `datapackage.json` を開きます。同梱のテーブルを読むのにプロジェクトファイルやレジストリへの接続は不要です。

配布するテーブルは Apache Iceberg 形式で、データファイルには Parquet を使います。[統計](/ja/reference/profiles)、ガイド、添付ファイルを配布するときは、同じリリースの配下に置いて目録より先に転送し、公開後は変更しません。各テーブルの[配布用の参照先](/ja/reference/storage)を一つに固定します。

## 配布用の目録はどこにあるか

`fdl build` が作る `dist/datapackage.json` には `version` がありません。タグを付けたコミットを配布するときに、タグ名を `version` に記録します。再ビルドは不要です。`fdl push` は[開発履歴を同期](/ja/spec/storage)するだけです。

| 配布方法 | 配布用の `datapackage.json` |
| --- | --- |
| `fdl publish PREFIX --tag VERSION` | `PREFIX/versions/VERSION/datapackage.json` |
| `fdl publish HANDLE/NAME --tag VERSION` | [レジストリのバージョン一覧](/ja/spec/registry)で該当するバージョンの `path` が指すファイル |
| `fdl export --site --tag VERSION` | `site/dataset/datapackage.json` |

[静的サイト](/ja/guides/site)から `fdl install` で取得できるようにするには、出力時に `--base-url` で公開先の HTTPS URL を指定します。`fdl export --site --from URL` は既存の目録の URL と SHA-256 を固定し、閲覧画面だけを出力します。

統計、サンプル行、検索索引はコミットに含めたものだけを配布します。後から追加する場合は、新しいコミットに別のタグを付けます。配布時は保存先に依存する参照とハッシュを更新し、データと生成物の内容を維持します。

## 目録

UTF-8 の [Data Package 2.0](https://datapackage.org/standard/data-package/) オブジェクトを使います。JSON キーの重複は拒否します。`name`、`version`、空でない `resources` 配列を必須とし、[プロジェクトの命名規則](/ja/reference/project) を適用します。出典とライセンスの適用範囲を保持し、秘密情報、ビルドスクリプト、作業用カタログは含めません。

ルートの `$schema` には `https://datapackage.org/profiles/2.0/datapackage.json` を指定します。このプロファイルで目録を検証した後、以下の FDL の規則を確認します。プロファイルだけではリソース名の重複や Iceberg のスナップショットを正しく読み取れるかどうかを検証できません。

開発用の `fdl:scripts` と入力 CSV の `dialect` は除外します。明示的に共有する依存先だけを、[`fdl:dependencies`](/ja/spec/lock) に別名ごとに記録します。各項目には `publisher`、`name`、`version`、目録の固定 HTTPS URL（`descriptor`）とその `hash` が必要です。読み取り時にプロジェクトのコードは実行しません。

各リソースは一つのテーブルに対応します。

| フィールド | 条件 |
| --- | --- |
| `name` | 一意の `schema.table` |
| `type` | `table` |
| `format` | `iceberg` |
| `path` | 目録のディレクトリを基準にした一意の相対ファイルパス |
| `schema.fields` | 固定した Iceberg スキーマに対応する列名、列順、論理型 |
| `hash` | `sha256:` にファイル全体の SHA-256 を小文字の 16 進数 64 桁で続けた値 |
| `bytes` | 任意。指定時は実際のバイト数と一致 |

目録の各リソースのパスについて、正規化の前に絶対パス、空の区間、`.`、`..` を拒否します。デコードやシンボリックリンクによる配布先の外への参照も拒否します。列順、型、null、重複行を保持し、空のテーブルでもスキーマを保持します。矛盾するスキーマ宣言は拒否します。行順は保証しません。

`format: iceberg` のメタデータファイルからテーブルを読み取る方法は FDL の追加規則です。一般の Data Package クライアントで目録を開けても、行の取得には Iceberg への対応とこの規則の実装が必要です。

## テーブルの固定

`path` は不変の Iceberg メタデータ JSON を指します。リソースのハッシュとサイズの対象はそのファイルだけです。そこに記録された現在のスキーマとスナップショットを使い、対象の削除情報を適用します。スナップショットのないテーブルは空です。列の変更だけではスナップショット ID が変わらない場合があります。新しいメタデータやバージョンヒントを探して差し替えてはいけません。

配布先に合わせて参照先を確定し、利用者の権限でマニフェスト、データ、削除ファイルを読めることを確認します。すべてのテーブルが同じ時点の入力と一致することを確認します。DuckLake からビルドする場合は一つのスナップショットを使います。作業用カタログを配布物に含めず、リリースの保持期間中は参照先を保護します。

## 配布用の目録の例

[coffee_shop 1.0.0 の目録](/examples/coffee_shop/1.0.0/datapackage.json)から、4 テーブルのうち `main.sales` だけを抜粋しました。`hash` と `bytes` は [Iceberg メタデータ JSON](/examples/coffee_shop/1.0.0/tables/main/sales/metadata/00001.metadata.json) の値です。

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "coffee_shop",
  "title": "Coffee Shop",
  "version": "1.0.0",
  "resources": [
    {
      "name": "main.sales",
      "type": "table",
      "format": "iceberg",
      "path": "tables/main/sales/metadata/00001.metadata.json",
      "hash": "sha256:595875cf946d049a23deeacbf91694263d15a634d969d291f571dd6531058501",
      "bytes": 1244,
      "schema": {
        "fields": [
          {"name": "product", "type": "string"},
          {"name": "units", "type": "integer"},
          {"name": "revenue", "type": "integer"}
        ]
      }
    }
  ]
}
```

## 配布と読み取り

ローカルのディレクトリでもリモートの保存先でも同じ相対パスを使います。ローカルでは全体を検証してから成果物を置き換えます。直接書き込む場合は、保存済みのファイルを検証して不足分だけを転送します。目録の作成前でも個々のファイルには直接アクセスできるため、書き込み前に権限を設定します。

ストレージに直接配布する場合は、リソースの検証後に目録を上書き禁止で作成します。同じバージョンへの同時書き込みや再試行は、内容が一致する場合だけ成功します。最後に、転送開始時から `PREFIX/latest` が変わっていなければ、目録への相対パスを 1 行で書き込みます。`--no-latest` を指定するとこの更新を省きます。配布先が条件付きの書き込みに対応していない場合は停止します。

可変の参照はセッションごとに一度だけ解決します。目録と各ファイルのハッシュは個別に検証します。部分読み取りだけでファイル全体を検証済みとしてはいけません。切り戻すには保持中のリリースを選びます。整理時は保持中の全リリースから参照されるファイルを保護します。
