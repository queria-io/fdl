---
title: datapackage.lock
---

`datapackage.lock` は、プロジェクトで使うデータセットのバージョンと参照先を記録します。通常の読み取りでは、レジストリの一覧を取得せず、記録した目録とハッシュを使います。依存先がなければファイルは不要です。

## 同じリリースを二つの別名で使う例

[レジストリ API](/ja/reference/registry-api) の例では、`example/coffee_shop` の既定のバージョンは `1.0.0` です。次のコマンドは例示用のレジストリを指定しています。

```sh
fdl install example/coffee_shop@1.0.0 --as monthly --registry https://registry.example.org
fdl install example/coffee_shop --as daily --registry https://registry.example.org
```

`monthly` と `daily` は同じリリース `p1` を参照します。バージョンを省略した `daily` だけが通常の更新対象です。

```json
{
  "roots": {"monthly": "p1", "daily": "p1"},
  "datasets": {
    "p1": {
      "publisher": "https://registry.example.org/publishers/p42",
      "name": "coffee_shop",
      "version": "1.0.0",
      "descriptor": "https://registry.example.org/example/coffee_shop/versions/1.0.0/datapackage.json",
      "hash": "sha256:132edecaa71fdbdcbbe10569ca2b22478dbb33620ef236d36d975a789e5a3e07",
      "dependencies": {}
    }
  },
  "tracking": {
    "daily": "https://registry.example.org/example/coffee_shop/datapackage.json"
  }
}
```

`hash` は[配布用の目録](/examples/coffee_shop/1.0.0/datapackage.json)の SHA-256 です。SQL では `monthly.main.sales` と `daily.main.sales` で同じテーブルを参照できます。

## 解決規則

キーが重複しない UTF-8 の JSON を使います。

| 項目 | 内容 |
| --- | --- |
| `roots` | 直接依存の別名と、ファイル内でのみ有効な `datasets` のキーの対応。SQL の最上位で使えるのはこの別名だけです。 |
| `datasets` | リリースごとの記録。`publisher`、`name`、`version` の組で識別します。 |
| `datasets` 内の `dependencies` | そのリリースが依存する別名と、同じファイル内の `datasets` のキーの対応。 |
| `tracking` | 任意。通常の更新対象となる `roots` の別名と、取得元のバージョン一覧の HTTPS URL の対応。省略するとすべて固定です。 |

`roots` のキーには `--as` で指定した別名を使い、省略時はデータセット名を使います。[名前が衝突した場合](/ja/guides/install)はロックを変更せず、未使用の別名を案内します。

- レジストリ経由では `publisher` に恒久 ID（`fdl:publisher`）、`descriptor` に解決済みの固定 HTTPS URL、`hash` に登録済みのハッシュを記録します。
- レジストリを経由しない場合は、プロジェクト内で変わらない公開者キーを割り当てます。ローカルの `descriptor` はプロジェクトを基準に解決します。例えば `../releases/places/versions/1.0.0/datapackage.json` です。
- `hash` は JSON を解析する前の目録のバイト列から計算し、`sha256:` に小文字の 16 進数 64 桁を続けます。参照先が失われた場合やハッシュが異なる場合は、別のリリースに切り替えずに停止します。

[配布用の目録](/ja/spec/)に `fdl:dependencies` があれば、別名ごとの `publisher`、`name`、`version`、`descriptor`（固定 HTTPS URL）、`hash` を再帰的にたどります。プロジェクトのコードは実行しません。手元にインストールしただけでは配布用の依存先に加わりません。

## 別名ごとの更新設定

| 操作 | 動作 |
| --- | --- |
| `fdl update` | `tracking` にある別名をまとめて更新します。 |
| `fdl update ALIAS` | 指定した別名だけを更新します。固定中ならスキップし、未登録ならエラーです。 |
| `fdl update ALIAS --from DESCRIPTOR` | 指定した取得先に切り替えます。同じリリースを選んだ場合も更新設定を変更します。 |

通常の更新では、レジストリ設定が変わっていても保存済みの一覧 URL を使います。同じ一覧は一度だけ取得し、公開者 ID とデータセット名を照合して、[公開中の既定のバージョン](/ja/spec/registry)を一つ選びます。対象がなければ通信も書き込みもせずに正常終了します。

例えば、既定のバージョンが `1.0.1` に変わった後で `fdl update daily` を実行すると、`daily` は新しいリリースを参照します。`monthly` が使う `p1` とそのハッシュは変わりません。

`--from` には別名が必須です。`handle/dataset` を指定するとその時点の既定のバージョンに切り替え、一覧 URL を `tracking` に記録します。`handle/dataset@version`、HTTPS URL、ローカルパスなら、その別名を `tracking` から外して固定します。[更新例](/ja/guides/dependencies)も参照してください。

更新対象以外の直接依存を保ち、間接依存は各リリースの固定参照に従います。参照先の欠落、循環、別名の衝突、同じリリースのハッシュの不一致はエラーです。依存関係全体の検証後にロックファイルを一括で置き換えます。1 件でも失敗したら元のファイルを維持します。
