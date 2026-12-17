---
title: FDL · Frozen Data Lake
---

FDL はデータファイルに表の名前を付け、SQL で使える静的データベースにまとめるツールです。バージョンを付けてファイルとして配布でき、利用者はデータベースサーバーを立てずに手元で検索できます。

例えば、作成者が `data/places.csv` に `main.places` という表名を付けます。利用者は[パッケージを geo という名前でインストール](/ja/guides/dependencies)して、郵便番号で町名を検索できます。

```sql
SELECT town
FROM geo.main.places
WHERE postal_code = '0012345'
ORDER BY town
```

CSV の区切り文字や見出しの扱い、列の型は、作成側で表を作るときに確定します。元ファイルの場所や区切り文字が変わっても、表名と列の定義が同じなら、利用者は同じ SQL を使えます。新しいバージョンを取り込む時期も利用者が選べます。

## 目的から探す

- [はじめての FDL](/ja/getting-started) で CSV からパッケージを作り、手元で結果を確かめます。
- [dbt で表を作る](/ja/guides/dbt) では、既存のモデルとテストを使います。
- [表と列に説明を付ける](/ja/guides/metadata) · [統計とプレビュー](/ja/reference/profiles) · [リリースの読み取りと結果の出力](/ja/reference/storage)
- [リリースを配布する](/ja/guides/share) では、同僚に渡す方法と HTTP で配信する方法を説明します。
- [依存関係を管理する](/ja/guides/dependencies) では、受け取ったデータを固定し、訂正を取り込みます。
- [パッケージを結合する](/ja/guides/join) では、手元の名前を使って SQL を書きます。

## 配布するものと手元に残すもの

FDL は DuckDB で DuckLake の表を作成・更新します。配布時には DuckLake のスナップショットを一つ固定し、その時点の各表を Apache Iceberg 形式で公開します。利用者は `datapackage.json` から表を開けるため、作成者の作業用カタログは不要です。

プロジェクトには元データとビルド手順を置きます。ビルド時にデータを[リモートストレージ](/ja/reference/storage)に直接書き込むことも、手元の `dist/` に一式を出力することもできます。中の目録に、どの表がどのファイルに入っているかが記録されます。特定のバージョンを配布したものをリリースと呼びます。プロジェクトを編集しても、配布済みのリリースは変わりません。

操作は [コマンド一覧](/ja/reference/cli)、設定は [datapackage.json](/ja/reference/project) を参照してください。別のツールで読み書きする場合は [パッケージ形式](/ja/spec/) と [ロックファイル](/ja/spec/lock) を参照してください。
