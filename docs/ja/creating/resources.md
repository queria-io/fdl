---
title: ファイルをパッケージに含める
description: 名前付きファイル、ガイド、各行から参照するファイルを配布します。
---

利用者がファイルを探す方法に合わせて、指定する場所を選びます。

| 配布するもの | 指定する場所 |
| --- | --- |
| 分析モデル、スクリプト、データ辞書 | `datapackage.json` の `resources` に名前を付けて記載 |
| 読む人のための説明や参考資料 | README、Markdown のリンク、または `documents` |
| 公園の入口ごとの道順など、各行に対応するファイル | 表の説明ファイルで列に `asset: true` を指定 |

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
- `path` にはデータセットのディレクトリからの相対パスを 1 つ指定します。同じファイルの宣言は `resources` か `documents` のいずれか一方に書いてください。`tables/` 配下、隠しファイルや隠しディレクトリ、シンボリックリンク、ルートの `README.md`・`datapackage.json`・`fdl-lock.json` は指定できません。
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
- データセット・スキーマ・テーブルの `documents` に書いたファイルと、データセットの `image`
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

## 行ごとにファイルを添付する

公園の入り口の位置と、道順を書いたテキストファイルを公開します。FDL、`shasum` を用意し、空のフォルダから始めます。

Git の `user.name` を設定していない場合は、環境変数 `FDL_AUTHOR_NAME` に公開する名前を設定します。

### ファイルを用意する

ファイルを参照する列（asset）には、ファイルの SHA-256 ハッシュを小文字の 16 進数で入れます。ハッシュに拡張子を付けた名前で、ファイルを `data/assets/` に置きます。次の手順でもハッシュを使うので、同じシェルで作業を続けます。

```sh
mkdir parks && cd parks
fdl init
mkdir -p data/assets
echo 'Use the north gate.' > directions.txt
hash=$(shasum -a 256 directions.txt | cut -d ' ' -f 1)
cp directions.txt "data/assets/$hash.txt"
```

### ジオメトリ列を作る

位置を Parquet の `GEOMETRY` 列に書き込みます。2 列目には道順のファイルのハッシュを入れます。

```sh
echo "
COPY (SELECT 'POINT (1 2)'::GEOMETRY AS shape, '$hash' AS directions)
TO 'entrances.parquet' (FORMAT PARQUET, GEOPARQUET_VERSION 'BOTH');
" | fdl sql -
fdl add entrances.parquet
```

`fdl add` は `shape` の型を `any` と表示します。Iceberg には `geometry` 型として記録します。FDL は `fdl add` や DuckLake から取り込んだ最上位のジオメトリ列を Iceberg v3 の geometry として公開します。座標参照系（CRS）は Parquet の `GEOMETRY` 注釈から読み取り、座標はそのまま使います。既定の CRS は `OGC:CRS84`（経度、緯度）です。同じ列にはすべてのファイルで同じ CRS を使います。

### ファイルを参照する列を指定して公開する

`parks` に次の内容を `entrances.fdl.yml` として保存します。

```yaml
table: main.entrances
columns:
  - name: directions
    asset: true
```

```sh
fdl host add ../parks-site --url http://localhost:8471/
fdl commit
fdl publish
cat "../parks-site/assets/$hash"
```

最後のコマンドで `Use the north gate.` と表示されます。読む人は、公開先の URL の下の `assets/<hash>` からファイルを取得できます。コミットの目録にはファイルごとに 1 件ずつ、`fdl:role` が `asset` のリソースが入ります。`fdl:about` にはファイルを参照するテーブルが並びます。

`fdl commit` は新しいファイルのハッシュを照合します。どの行からも参照されていないファイルは対象外です。前のコミットにあるファイルは再利用できます。新しいファイルが見つからないとコミットは停止します。


作業中の表で点とファイルのハッシュを確認します。

```sh
echo 'SELECT ST_AsText(shape), directions FROM main.entrances' | fdl sql -
```

結果に `POINT (1 2)` と `directions.txt` の SHA-256 が表示されます。[公開したパッケージを SQL で読む](/ja/using/sql)場合は、出力フォルダを Range 要求に対応した HTTP サーバーで配信してください。
