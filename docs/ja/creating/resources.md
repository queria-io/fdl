---
title: ファイルをパッケージに含める
description: 名前付きファイル、ガイド、各行から参照するファイルを配布します。
---

利用者がファイルを探す方法に合わせて、指定する場所を選びます。

| 配布するもの | 指定する場所 |
| --- | --- |
| 分析モデル、スクリプト、データ辞書 | `datapackage.json` の `resources` に名前を付けて記載 |
| 読む人のための説明や参考資料 | README、Markdown のリンク、または `resources` |
| 公園の入口ごとの道順など、各行に対応するファイル | `fdl.resources.name` への外部キー |

名前付きファイルだけのパッケージも作れます。表や依存先、明示的に指定したファイルがない場合、README だけではコミットできません。

## 名前付きファイル

[ほかのデータセット](/ja/using/install)を使う分析モデルは、テーブルを作らずに依存先のバージョンを固定して公開できます。モデルを `semantic/financials.ossie.yml` に保存し、`fdl init` が作った `datapackage.json` に次の項目を追加します。データセットの `id`、`name`、`dependencies` は残してください。

```json
{
  "resources": [
    { "name": "financials", "path": "semantic/financials.ossie.yml" }
  ]
}
```

- `name` にはパッケージ内で一意の名前を `[a-z0-9_][a-z0-9_.-]*` の形式で指定します。ファイルを移動して `path` を書き換えても、利用者は引き続き `financials` で参照できます。
- `path` にはデータセットのディレクトリからの相対パスを 1 つ指定します。同じファイルの宣言は一度だけ書いてください。`tables/` 配下、隠しファイルや隠しディレクトリ、シンボリックリンク、ルートの `README.md`・`datapackage.json`・`fdl-lock.json` は指定できません。
- `title`、`description`、`format`、`mediatype` を指定するときは、空でない文字列にします。FDL はファイルをそのまま保存します。内容の検証にはモデルに対応したツールを使ってください。

依存先と公開先を設定したら、通常の手順で公開します。

```sh
fdl install
fdl check
fdl commit -m "Add the financial model"
fdl push
fdl publish
```

ルートの `README.md` からは `[モデル](semantic/financials.ossie.yml)` のような相対パスでリンクできます。明示したファイルは Git の管理対象外でも配布されます。[コミットの目録](/ja/spec/package#名前付きファイルのリソース)には、ファイルの元の相対パスも記録されます。公開前にファイルの内容とパスの両方を確認してください。`fdl diff` で名前ごとに変更を確認できます。

内容・論理名・公開メタデータが同じなら、手元のパスの変更だけでは新しい版を作りません。名前付きファイルの削除・改名は破壊的変更です。復元には最後にコミットした相対パスを使います。

依存だけのパッケージも公開できます。空でない `dependencies` を宣言し、`fdl install`、`fdl check` の順に実行します。公開目録の `resources` は空配列にできます。固定先の更新だけでもコミットできます。復元時は配信先に問い合わせず固定した版を戻します。失効処理は依存先のデータを削除しません。

## 文書

FDL は、次のファイルをデータと一緒に、コミットの目録の resource として配ります。

- データセットのディレクトリの `README.md`（データセットのガイド）
- `*.fdl.md` のファイルの Markdown の本文
- これらのガイドの翻訳
- スキーマや表の説明に `resources: [guide.pdf, report.md]` のように書いたファイルと、データセットの `image`
- これらの Markdown がリンクする、データセットのディレクトリの中のファイル

`fdl check` は、次のコミットが配る文書をすべて表示します。公開する前に一覧を確認してください。FDL は文書を元のまま配ります。データセットの Markdown・HTML・SVG を表示するページを自分で作るときは、サニタイズする必要があります。

### ガイドの翻訳

ガイドは、データセットの `language` の言語で書きます。翻訳するには、ガイドの隣に、`.md` の前に BCP 47 の言語タグを入れた名前のファイルを置きます。

```
README.md              データセットのガイド
README.ja.md           その日本語訳
docs/sales.fdl.md      main.sales の説明。本文がガイドです
docs/sales.fdl.ja.md   そのガイドの日本語訳
```

言語タグは 2 文字の言語で始まるものに限ります。`README.old.md` は翻訳として扱いません。`*.fdl.md` の翻訳のファイルには、ガイドの本文だけを書きます。フロントマターは書きません。Git が無視している翻訳は、警告を出して配布しません。

翻訳は任意です。翻訳が無い言語では、読む側は元のガイドを表示します。

```sh
fdl check
```

```
document README.ja.md (ja of README.md)
document README.md
document docs/sales.fdl.ja.md (ja of docs/sales.fdl.md)
document docs/sales.fdl.md
descriptions checked
```

## 行からファイルを参照する

`fdl add --files` でファイルを取り込むと、FDL は作業用の表 `fdl.resources` に名前と保存先を記録します。まず空のディレクトリで、公園の道順を例に試します。

```sh
fdl init --name parks
mkdir directions
echo 'Use the north gate.' > directions/north.txt
fdl add --files directions --as guides
echo "CREATE TABLE entrances AS SELECT 1 AS id, 'guides/north.txt' AS guide" | fdl sql -
```

次の内容を `entrances.fdl.yml` に保存します。参照先の名前が存在しなければコミットは失敗します。

```yaml
table: main.entrances
foreign_keys:
  - fields: [guide]
    reference: {resource: fdl.resources, fields: [name]}
```

```sh
fdl commit -m "Add directions"
echo "SELECT e.id, f.path, f.mediatype, f.bytes, f.hash FROM main.entrances e JOIN fdl.resources f ON e.guide = f.name" | fdl sql -
```

公開後は同じ版の Iceberg カタログから上の 2 表を読み取れます。`path` は公開先のルートからの相対パスです。アプリでは表示前にメディア型と内容を確認してください。

## 取り込むファイルを選ぶ

- 単一ファイルの名前は既定でファイル名です。`fdl add --files report.pdf --as original` で名前を変更できます。
- ディレクトリでは配下の全ファイルが対象です。Git の除外設定に関係なく取り込むため、公開対象だけを置いてください。名前はディレクトリからの相対パスになり、`--as` はその先頭に付きます。隠しファイルやシンボリックリンクがあれば処理を中止します。
- すでに表がある場合は、`fdl add --files downloads --from main.publications --column object_key` で、その文字列列にある相対パスだけを取り込めます。NULL は除外し、重複したパスは一度だけ読みます。表の値は変わりません。参照を継続して検査するには、上の例のように外部キーを宣言します。
- 取り込み後に入力ファイルを変更したら、同じコマンドに `--replace` を付けて再実行します。入力から消えたファイルも、登録した名前は残ります。`fdl remove --files guides/north.txt` で 1 件を除外できます。参照している行も更新してください。元ファイルと公開済みの版には影響しません。
