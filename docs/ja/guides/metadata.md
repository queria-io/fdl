---
title: テーブルと列に説明を付ける
---

[CSV からテーブルを作る](/ja/guides/csv)で作成した `main.places` では、East と West の郵便番号が同じです。郵便番号だけでは町を特定できないことを、`postal_code` 列の説明に書いておきます。

## 説明ファイルを作る

`places/` で次のコマンドを実行します。プレビューが起動中なら、先に Ctrl+C で終了します。

```sh
fdl docs init main.places
```

[`fdl docs init`](/ja/reference/cli#fdl-docs) は、作業中のテーブルの列定義と既存のコメントから `main/places.fdl.yml` を作ります。作業中のテーブルがなければ、現在のコミットを使います。

テーブル名を省略すると、説明ファイルがないテーブルすべてが対象です。既存の `.fdl.yml` や `.fdl.md` は上書きしません。

## テーブルと列の説明を書く

`main/places.fdl.yml` を開き、次のように編集します。テーブルの `description` には 1 行が何を表すか、列の `description` には値の読み方や集計時の注意点を書きます。

```yaml
name: places
title: 町名一覧
description: 1 行が一つの町を表します。
columns:
  - name: postal_code
    title: 郵便番号
    description: 先頭のゼロを含む 7 桁の文字列です。複数の町が同じ郵便番号を使うことがあります。
  - name: town
    title: 町名
```

`main` はディレクトリ名で指定するので、ファイル内の `name` は `places` です。`title` は表示名です。SQL では引き続き `main.places` と `postal_code` を使います。

## 説明を確認して保存する

```sh
fdl docs validate
```

`fdl docs validate` はテーブル名や列名が定義と一致するか、説明に重複や矛盾がないかを確認します。エラーが出たら、該当箇所を直してから次のコマンドに進みます。

```sh
fdl commit
fdl preview
```

`fdl commit` は説明を含む新しいコミットを保存します。説明だけを変更した場合、データファイルは再利用します。変更した入力ファイルがあれば、その内容も取り込みます。

`fdl preview` が表示した URL を開き、[カタログ](/ja/reference/catalog)で `main.places` を選びます。`postal_code` に先ほどの説明が表示されます。確認したら Ctrl+C で終了します。

説明は `dist/datapackage.json` にも入ります。以前のリリースは変わりません。説明を付けた版を配布するには、新しいコミットに[タグを付けて配布](/ja/guides/share)します。

## ほかの書き方

### datapackage.json に直接書く

列の説明は、プロジェクト直下の [datapackage.json](/ja/reference/project) にも書けます。`main.places` の `schema.fields` から `postal_code` の項目を探し、`title` と `description` を追加します。

```json
{
  "name": "postal_code",
  "type": "string",
  "title": "郵便番号",
  "description": "先頭のゼロを含む 7 桁の文字列です。複数の町が同じ郵便番号を使うことがあります。"
}
```

同じ項目を JSON と YAML の両方に書く場合は、値を一致させてください。内容が異なると検証に失敗します。

### Markdown で使用例を添える

長い説明や使用例も配布する場合は、`main/places.fdl.yml` を `main/places.fdl.md` に変更し、冒頭の `---` で囲んだ部分に同じ YAML を書きます。同じテーブルに両方のファイルは置けません。

```markdown
---
name: places
title: 町名一覧
description: 1 行が一つの町を表します。
columns:
  - name: postal_code
    title: 郵便番号
    description: 先頭のゼロを含む 7 桁の文字列です。複数の町が同じ郵便番号を使うことがあります。
  - name: town
    title: 町名
---

# 郵便番号で町を検索する

同じ郵便番号で複数の町が見つかる場合は、町名も確認してください。
```

本文は配布物の `docs/main/places.md` に入ります。どちらの書き方でも、編集後は `fdl docs validate` と `fdl commit` で確認・保存します。

[dbt](/ja/integrations/dbt) などで管理している説明を使う場合は、[ビルドスクリプト](/ja/guides/scripts)でテーブルごとのファイルに変換します。スクリプトも実行するには `fdl build` を使います。`fdl commit` はスクリプトを実行しません。

## 説明に含める内容

- データセットには、出典、貢献者、ライセンスを記載します。テーブルごとに出典や利用条件が違う場合は、各テーブルに記載します。
- 調査対象と実際の収録範囲を区別します。例えば、全国調査で未回答の地域があれば、その旨を添えます。[サンプル行](/ja/reference/profiles)だけでは全体の収録範囲はわかりません。
- 列には単位、欠損値の意味、結合時の注意点を書きます。この例の郵便番号のように、複数の行で同じ値を取る列は単独で主キーにできません。
