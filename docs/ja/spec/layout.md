---
title: 配置
description: FDL が公開先に書くファイルと、読む人が最初に読むファイル。
---

公開先は、バケットのプレフィックスかフォルダで、HTTP で配信されます。このページは、その下のファイルの一覧です。形式は、プレビューのリリースの間で変わることがあります。

| パス | 内容 |
| --- | --- |
| `datapackage.json` | バージョンの一覧 |
| `releases/<version>.json` | 公開ごとの記録 |
| `commits/<commit>.json` | コミットの目録 |
| `commits/<commit>.db` | DuckLake カタログのコピー（データセットにカタログがある場合） |
| `commits/HEAD` | DuckLake カタログを最後に push したコミット |
| `catalog/<commit>/<schema>.<table>/metadata/` | 1 つのテーブルの Iceberg メタデータ |
| `rest/v1/config` | Iceberg REST カタログ。最新のバージョンを指します |
| `rest/v1/<commit>/…` | 最新のバージョンを読む人への REST の応答 |
| `rest/<commit>/v1/…` | 1 つのコミットを読む人への REST の応答 |
| `tables/…` | データファイル |
| `assets/<SHA-256>` | 文書と、テーブルが名前を挙げるファイル |
| `profiles/<SHA-256>.json` | 1 つのテーブルの要約 |
| `index.html` | 人が読むページ（ローカルのフォルダだけ） |

`<commit>` は UUIDv7 です。`1.2.0` のようなバージョン番号は、バージョンの一覧がコミットに付けるラベルです。

## バージョンの一覧

ルートの `datapackage.json` は [Data Package](https://datapackage.org/) で、公開済みのバージョンを resource として持ちます。読む人はここから読み始めます。

```json
{
  "name": "shop",
  "profile": "data-package-catalog",
  "resources": [
    {
      "name": "1.0.0",
      "profile": "data-package",
      "format": "json",
      "path": "commits/<commit>.json",
      "hash": "sha256:<SHA-256 of the manifest>",
      "fdl:version": "1.0.0",
      "fdl:commit": "<commit>",
      "fdl:catalog": "catalog/<commit>/"
    }
  ]
}
```

- 最新のバージョンは、番号が最も大きいものです
- 各項目は `created`・`fdl:author`・`fdl:published` を持ちます。メッセージがある場合は `fdl:message`、復元した場合は `fdl:restored` も持ちます
- `fdl:expired` と `fdl:withdrawn` は、データを削除したバージョンに付きます。その番号は再利用しません

バージョンの一覧、`rest/v1/config`、`commits/` 以下のファイルのキャッシュ期間は最長 1 分にします。FDL は一覧、設定、`commits/HEAD` を更新します。公開を取り下げると対象の目録を置き換えます。ローカルのフォルダでは、FDL が生成した `index.html` も最新のバージョンに合わせて更新します。ほかの公開ファイルは一度だけ書き込みます。

## 公開の記録

`releases/<version>.json` は、公開した時点のバージョンの一覧の項目を持ちます。記録は変更しません。`fdl expire` と `fdl withdraw` は `releases/<version>.expired.json` と `releases/<version>.withdrawn.json` を追加します。`fdl repair` は、これらの記録からバージョンの一覧を作り直します。読む人には必要ありません。

## コミットの目録

`commits/<commit>.json` は、1 つのコミットを記述する Data Package です。ルートにデータセットの題名・説明・ライセンス、`fdl:schemas` にスキーマ、resource にテーブルと文書を 1 つずつ持ちます。

テーブルの resource の名前は `<schema>.<table>` です。`fdl add` でスキーマ `main` に取り込んだテーブルは、名前がテーブル名だけです。テーブルの resource は、`schema.fields` に列、`fdl:files` にデータファイル、要約がある場合は `fdl:profile` にその参照を持ちます。パスはデータセットのルートからの相対パスです。各ファイルは `path` と `bytes` を持ち、FDL が読めた場合は `hash` も持ちます。

文書の resource は、`fdl:files` の代わりに `assets/` の下の `path` を持ちます。

```json
{
  "name": "README.md",
  "path": "assets/<SHA-256 of the content>",
  "bytes": 7,
  "hash": "sha256:<SHA-256 of the content>",
  "mediatype": "text/markdown",
  "fdl:about": [""],
  "fdl:role": "guide"
}
```

`fdl:about` は、その文書が説明するスキーマとテーブルの一覧です。データセットは空文字列で表します。`fdl:role` は `guide`・`image`・`asset` のいずれかです。ガイドの翻訳は、このどちらも持ちません。`fdl:translationOf` に元のガイドの名前を、`fdl:language` に BCP 47 の言語タグを書きます。元のガイドの言語は、データセットの `language` です。

目録のほかのプロパティは次のとおりです。

| プロパティ | 内容 |
| --- | --- |
| `fdl:id` | データセットの変わらない ID |
| `fdl:commit` | このコミットの ID |
| `created`・`fdl:author`・`fdl:message` | コミットの時刻・作者・メッセージ |
| `fdl:gitHead` | チェックアウトしていた Git のコミット（ある場合） |
| `fdl:restored` | 内容を復元した元のコミット（ある場合） |
| `fdl:base` | `--data-only` と `--meta-only` で、もう一方の部分を取った元のコミット |
| `fdl:ducklakeCatalog` | DuckLake カタログのコピー（データセットにカタログがある場合） |
| `fdl:upstreams` | データを作るのに読んだデータセットのバージョン（ある場合） |
| `fdl:definitions` | 識別子の定義を参照したデータセットのバージョンと識別子名 |

`fdl withdraw` の後、取り下げたバージョンの目録は、理由と削除したパス（`fdl:deleted`）の記録に置き換わります。

## Iceberg メタデータ

`fdl push` は、コミットの各テーブルについて、Iceberg v3 のメタデータを `catalog/<commit>/<schema>.<table>/metadata/v1.metadata.json` に書きます。メタデータは、データファイルを公開先の読み取り用 URL の下の完全な URL で指します。そのため、ファイルはその URL から配信する必要があります。

`fdl push` は静的な Iceberg REST カタログも書きます。名前空間とテーブルの一覧と読み込みの応答を、`rest/<commit>/v1/` と `rest/v1/<commit>/` の下に置きます。`fdl publish` は `rest/v1/config` を書きます。その `overrides.prefix` が最新のバージョンのコミット ID です。

ローカルのフォルダでは `namespaces` をファイルとディレクトリの両方にできないので、一覧は `namespaces/index.html` のように各ディレクトリの `index.html` に書きます。中身は同じ JSON です。Web サーバーは、ディレクトリへのリクエストに、その `index.html` を返す必要があります。末尾に `/` を付ける URL へリダイレクトしてから返してもかまいません。

## データファイル

データファイルは書いた場所に残り、書き換えません。変更の無いファイルは、バージョンの間で共有します。`fdl add` で取り込んだテーブルのファイルは `tables/` の下にあります。DuckLake のデータセットでは、DuckLake が書いた場所、つまり `fdl:ducklake` が指すパスの下にあります。

## 公開先に必要なこと

- 読み取り用 URL の下のファイルを、HTTP の GET と Range リクエストで配信すること
- 書き込みには、読み取り、書き込み、条件付き PUT が必要です。`fdl repair` には一覧の権限、`fdl expire` と `fdl withdraw` には一覧と削除の権限が必要です
- Amazon S3 では、`fdl push` と `fdl publish` にも一覧の権限が必要です。一覧の権限が無いと、S3 は存在しないファイルに 404 ではなく 403 を返すためです

## コミットのマニフェストに記録するキー

テーブルの主キーは `primary_key`、一意な列の組は `schema.uniqueKeys`、外部キーは `schema.foreignKeys` に記録します。外部キーの `fields` と `reference.fields` は同じ位置の列どうしが対応します。`reference.resource` には同じコミットの参照先テーブル名を指定し、自己参照では省略します。参照先には主キーか一意キーが必要です。

主キーは NULL を許しません。一意キーと外部キーは、構成する列のどれかが NULL の行を検査から除きます。全列に値がある外部キーには参照先の行が必要です。`fdl:unchecked` に `primary_key`、`unique_keys`、`foreign_keys` がある場合、該当する種類の制約は未確認です。

一意キーまたは外部キーがあるテーブルでは、すべての検査に通ると `fdl:unchecked` は空配列になります。この配列がない古いマニフェストには、検査せずに転記したキーが含まれることがあります。どちらのテーブルが変わっても参照を再検査します。一方のデータだけが手元にあり、もう一方が公開先にしかない場合は、外部キーを未確認と記録します。
