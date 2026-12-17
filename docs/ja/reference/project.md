---
title: datapackage.json
---

プロジェクトの定義はルートの `datapackage.json` にまとめます。[はじめての FDL](/ja/getting-started) で CSV を追加すると、次の内容になります。

```json
{
  "name": "places",
  "version": "1.0.0",
  "resources": [
    {
      "name": "main.places",
      "type": "table",
      "path": "data/places.csv",
      "format": "csv",
      "schema": {
        "fields": [
          {"name": "postal_code", "type": "string"},
          {"name": "town", "type": "string"}
        ]
      }
    }
  ]
}
```

`datapackage.json` と、依存先を固定した `datapackage.lock` をバージョン管理します。手元の `.fdl/` と生成物の `dist/` は除外します。

## 名前とバージョン

パッケージ名、依存先の別名、スキーマ名、表名はそれぞれ `^[a-z_][a-z0-9_]*$` に従います。表の指定にはスキーマ名と表名が必要です。バージョンは `^[A-Za-z0-9][A-Za-z0-9._-]*$` に従い、完全一致で比較します。`1.0` と `1.0.0` は別の値です。

## 表

表ごとに `resources` に要素を追加します。`path` はこのファイルからの相対パスです。`format` は `csv` とし、`schema.fields` に見出しの順で列を並べます。CSV は UTF-8 で、列名の重複は認めません。

| 型 | 値 |
| --- | --- |
| `string` | 空白と先頭のゼロを保持する UTF-8 文字列 |
| `integer` | 符号付き 64 ビット整数 |
| `number` | 64 ビット浮動小数点数 |
| `boolean` | 真偽値 |

引用符のない空欄は null、引用符で囲んだ空欄は空文字列です。変換エラーにはファイル、行、列が表示されます。該当する値か宣言した型を修正して再ビルドしてください。

## ビルド結果

`fdl build` はルートの定義を変更せず、[dist/datapackage.json](/ja/spec/) を生成します。パッケージ名、バージョン、説明、表名、列定義を引き継ぎ、各表の参照先を Parquet に変更して出力のハッシュを記録します。修正はルートの定義に加えて再ビルドします。
