---
title: 配置
description: FDL が公開先に書くファイルと、読む人が最初に読むファイル。
---

公開先は、バケットのプレフィックスかフォルダで、HTTP で配信されます。このページは、その下のファイルの一覧です。形式は、プレビューのリリースの間で変わることがあります。

```
datapackage.json                              バージョンの一覧
releases/<version>.json                       公開ごとの記録
commits/<commit>.json                         コミットの目録
commits/<commit>.db                           DuckLake カタログのコピー（データセットにカタログがある場合）
commits/HEAD                                  DuckLake カタログを最後に push したコミット
catalog/<commit>/<schema>.<table>/metadata/   1 つのテーブルの Iceberg メタデータ
rest/v1/config                                Iceberg REST カタログ。最新のバージョンを指します
rest/v1/<commit>/…                            最新のバージョンを読む人への REST の応答
rest/<commit>/v1/…                            1 つのコミットを読む人への REST の応答
tables/…                                      データファイル
assets/<SHA-256>                              文書と、テーブルが名前を挙げるファイル
profiles/<SHA-256>.json                       1 つのテーブルの要約
index.html                                    人が読むページ（ローカルのフォルダだけ）
```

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
      "hash": "sha256:<目録の SHA-256>",
      "fdl:version": "1.0.0",
      "fdl:commit": "<commit>",
      "fdl:catalog": "catalog/<commit>/"
    }
  ]
}
```

- 最新のバージョンは、番号が最も大きいものです
- 各項目は `created`・`fdl:author`・`fdl:message`・`fdl:published` も持ちます。以前のコミットを復元したコミットは `fdl:restored` も持ちます
- `fdl:expired` と `fdl:withdrawn` は、データを削除したバージョンに付きます。その番号は再利用しません

FDL は、この一覧と `rest/v1/config`・`commits/HEAD` の 3 つのファイルを置き換えます。`fdl withdraw` は、取り下げたバージョンの目録も置き換えます。これらのファイルと `commits/` の下のファイルは、キャッシュに 1 分より長く残さないでください。ほかのファイルはすべて 1 度だけ書きます。

## 公開の記録

`releases/<version>.json` は、公開した時点のバージョンの一覧の項目を持ちます。記録は変更しません。`fdl expire` と `fdl withdraw` は `releases/<version>.expired.json` と `releases/<version>.withdrawn.json` を追加します。`fdl repair` は、これらの記録からバージョンの一覧を作り直します。読む人には必要ありません。

## コミットの目録

`commits/<commit>.json` は、1 つのコミットを記述する Data Package です。ルートにデータセットの題名・説明・ライセンス、`fdl:schemas` にスキーマ、resource にテーブルと文書を 1 つずつ持ちます。

テーブルの resource の名前は `<schema>.<table>` です。`fdl add` で取り込んだテーブルはスキーマ `main` に入り、名前はテーブル名だけです。テーブルの resource は、`schema.fields` に列、`fdl:files` にデータファイル、`fdl:profile` に要約への参照を持ちます。パスはデータセットのルートからの相対パスです。各ファイルは `path` と `bytes` を持ち、FDL が読めた場合は `hash` も持ちます。

文書の resource は、`fdl:files` の代わりに `assets/` の下の `path` を持ちます。

```json
{
  "name": "README.md",
  "path": "assets/<内容の SHA-256>",
  "bytes": 34,
  "hash": "sha256:<内容の SHA-256>",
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
