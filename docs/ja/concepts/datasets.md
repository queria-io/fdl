---
title: データセット
---

データセットは、関連する表とその説明を一つの名前でまとめたものです。例えば `coffee_shop` には、顧客、商品、注文、売上の 4 つの表があります。利用者はデータセットを一度インストールすれば、すべての表を SQL で参照できます。

作成者はプロジェクトで表を作り、配布するときにデータと説明をパッケージ化します。FDL は目録に [Data Package 2.0](https://datapackage.org/standard/data-package/) 規格を使います。特定のバージョンのデータセットを配布したものを[リリース](/ja/concepts/versioning)と呼びます。

## どちらの datapackage.json を編集する？

編集するのはプロジェクトのルートにあるファイルだけです。`fdl build` がその定義を読み、利用者向けにもう一つのファイルを生成します。

| 項目 | [開発用](/ja/reference/project) | [配布用（ローカルビルド）](/ja/spec/) |
| --- | --- | --- |
| 場所 | `datapackage.json` | `dist/datapackage.json` |
| 役割 | 表をどう作るか | 完成した表をどう開くか |
| サンプルの `resources` | 入力の CSV 3 件 | 完成した Iceberg の表 4 件 |
| 売上表 `main.sales` | `fdl:build` で `models/sales.sql` を指定 | 表の参照先として Iceberg のメタデータを指定 |
| 共有方法 | 定義とソースを Git で管理 | 目録と参照先のファイルを一緒に配布 |

データセット名、バージョン、説明は配布用にも引き継がれます。利用者は作成者の SQL を実行せずに売上表を読めます。訂正するときは開発用の定義や元データを修正し、新しいバージョンをビルドします。

## SQL での表の名前

作成元のプロジェクトでは売上の表を `main.sales` と書きます。レポート用のプロジェクトで `cafe` という名前を付けて[データセットをインストール](/ja/guides/dependencies)すると、次のように 3 つの名前を並べて同じ表を参照できます。

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC
```

別名の `cafe` はレポート側で決めます。スキーマ名の `main` と表名の `sales` はデータセット側で定義します。この仕組みにより、[異なるデータセットの表を結合](/ja/guides/join)するときに、同名の表も区別できます。
