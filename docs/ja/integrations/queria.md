---
title: Queria
---

公式 CLI は名前の解決に既定で Queria を使います。登録前に[接続先の設定](/ja/reference/configuration)を確認してください。別のサービスを使う場合は[レジストリへの登録手順](/ja/guides/registry)を参照してください。

閲覧画面とデータセットは自分の静的サイトで配信できます。Queria には名前、バージョン、検証済みのリリースへのリンクを登録します。登録は任意です。

## コーヒーショップのサイトを公開する

[Getting Started](/ja/getting-started) でタグ `1.0.0` を付けた `coffee_shop/` で、バージョン `1.0.0` の公開先を決めます。以下のドメインと公開者名は自分のものに置き換えてください。

```sh
fdl export --site --tag 1.0.0 --base-url https://example.org/coffee_shop/1.0.0/
```

`site/` の中身をこの URL で公開します。出力コマンドでは外部に書き込みません。次回のデプロイでもこのディレクトリを残してください。

| 利用方法 | URL |
| --- | --- |
| ブラウザーで閲覧 | `https://example.org/coffee_shop/1.0.0/` |
| FDL から接続 | `https://example.org/coffee_shop/1.0.0/dataset/datapackage.json` |

手元のプレビューを停止してサイトを開きます。次に、別の作業場所で Queria を経由せずにリリースを確認します。

```sh
fdl init report
cd report
fdl install https://example.org/coffee_shop/1.0.0/dataset/datapackage.json --as cafe
fdl preview
```

表示された URL を開き、SQL エディターで次のクエリを実行します。確認後、ターミナルで Ctrl+C を押して終了します。

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC;
```

Latte（15）と Espresso（12）が返ります。[部分取得の応答](/ja/guides/share)と、外部のブラウザーから利用する場合の CORS 設定も確認します。配信先のファイルサイズ制限には SQL の実行に必要なファイルも含めてください。`--from` でサイトを出力した場合はデータセットが同梱されないため、元のリリースの URL を使います。

## リリースを登録する

公開者の `coffee_shop/` に戻ります。Queria で `@example` の登録権限を持つアカウントで認証し、検索できる状態にする前に公開内容とライセンスを確認します。

```sh
fdl registry publish @example/coffee_shop --from https://example.org/coffee_shop/1.0.0/dataset/datapackage.json
```

Queria は公開者の権限、公開済みの目録とその参照先を検証し、公開者 ID、名前、バージョン、URL、目録の SHA-256 を記録します。データファイルは自分のサイトに残ります。サイトのアップロードやアクセス権の変更は行いません。

## 登録した名前で使う

新しいプロジェクトでは、登録した名前でデータセットを指定できます。SQL はそのまま使えます。

```sh
fdl install @example/coffee_shop@1.0.0 --as cafe
fdl preview
```

先ほどの SQL を実行し、Ctrl+C でプレビューを終了します。プロジェクトを作らずに[登録済みのリリースを DuckDB から直接参照](/ja/integrations/duckdb)することもできます。

新しいディレクトリで始めるには、親ディレクトリで次のコマンドを実行します。

```sh
fdl clone @example/coffee_shop@1.0.0 cafe_analysis
cd cafe_analysis
fdl preview
```

表示された URL を開き、SQL エディターで次のクエリを実行します。確認後、ターミナルで Ctrl+C を押して終了します。

```sql
SELECT product, revenue FROM coffee_shop.main.sales ORDER BY revenue DESC;
```

新しいプロジェクトは指定したリリースを依存先として固定します。自分のテーブルも追加できます。公開者の元の CSV、SQL モデル、Git 履歴は含みません。ビルド手順を編集するにはソースリポジトリを取得してください。

## データを更新する

変更をビルドして新しいタグを付け、別の URL に出力・配置してから、その URL を登録します。登録だけが失敗した場合は原因を解消して再試行できます。内容が同じなら再配置は不要です。以前のバージョンも残しておきます。`report/` で新しいバージョンに切り替えるときは、次のコマンドを実行します。

```sh
fdl update cafe --from @example/coffee_shop@1.0.1
```

`report/` で `fdl preview` を再起動し、更新した `cafe` のテーブルを確認します。`cafe_analysis/` は引き続き `1.0.0` を参照します。

## カタログを Queria と同期する

[カタログの URL を登録](/ja/guides/registry)すると、Queria は公開者の権限と取得元を確認し、[DCAT 3 の一覧](/ja/spec/catalog)を定期的に取得します。単一のリリースを登録した場合は、ほかのバージョンを自動で登録しません。

Queria は新しいリリースの `datapackage.json` と参照先を検証し、検索用のメタデータを更新します。利用者は複数の公開者のデータセットをまとめて検索し、データは公開元から取得できます。

同じバージョンの URL やハッシュが変わった場合は登録を拒否します。カタログの取得や検証に失敗した場合は前回の登録を維持します。一覧から項目が消えても、登録済みのバージョンを撤回するには公開者による別の操作が必要です。
