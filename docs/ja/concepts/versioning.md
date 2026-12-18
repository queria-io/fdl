---
title: バージョン管理
---

コミットは、データセットの状態を ID 付きで保存したものです。データ、説明、統計、索引のどれかを変更したら、新しいコミットを作ります。

タグは、コミットに付けるバージョン名です。タグ付きのコミットを配布用に書き出したものをリリースと呼びます。アクセス権は保存先で管理します。

## ブランチで変更を分ける

`fdl branch update-facilities` で現在のコミットからブランチを作り、そこで作業します。`fdl switch main` で戻り、`fdl merge update-facilities` で変更を取り込みます。

データセットの履歴が分岐した場合、FDL は行の変更を自動で統合せずに停止します。[レジストリ](/ja/concepts/registries)ではデータセット単位で掲載内容を比較し、別々のデータセットへの変更を統合できます。

データセットのタグは配布する内容を選びます。そのリリースをいつ掲載するかは、レジストリ側の `main` で管理します。

## レビューしたコミットを配布する

自治体の施設一覧を例にします。担当者が [ビルド](/ja/concepts/storage)し、表示されたコミット ID を承認者に伝えます。以下では ID を `a1b2c3` とします。

チームだけがアクセスできるリポジトリを用意します。`fdl push` で過去のコミットも共有するため、開発履歴を閲覧できる人に権限を限定します。

```sh
fdl build
fdl push ../private/facilities
```

承認者は初回に履歴を取得し、指定された ID を確認します。

```sh
fdl clone --repository ../private/facilities review
cd review
fdl preview --commit a1b2c3
```

承認記録に ID を残します。次回は `review/` で `fdl pull` を実行します。手元の履歴とリモートの履歴が分岐している場合は停止します。

承認後、公開担当者は元のプロジェクトで確認済みの ID にタグを付け、[配布先に転送](/ja/guides/share)します。

```sh
fdl tag 2026-12 --commit a1b2c3
fdl publish ../releases/facilities --tag 2026-12
```

レビュー中に新しいコミットが増えても、`2026-12` は `a1b2c3` を指します。修正した場合は新しい ID をレビューし、別のタグを付けます。

## 後から統計を追加する

```sh
fdl build --no-profile
fdl tag 1.0.0
fdl profile
fdl commit -m "Add profiles"
fdl tag 1.0.1
```

`fdl profile` は作業領域に統計を生成します。`fdl commit` は変更のないデータファイルを再利用し、統計を含む新しいコミットを作ります。`1.0.0` に統計は追加されません。索引も `fdl index` と `fdl commit` で同様に追加できます。

## 更新する時期を選ぶ

`coffee_shop` の注文を訂正して `1.0.1` を配布しても、月次レポートは[依存先を更新](/ja/guides/dependencies)するまで `1.0.0` を使います。更新後も SQL のテーブル名は `coffee_shop.main.sales` のままです。

選んだバージョンを記録する [datapackage.lock](/ja/spec/lock) はレポートと一緒に管理します。データ本体は含まれないため、リリースも保存してください。指定したリリースを取得できない場合、FDL は他のバージョンに切り替えず、エラーで停止します。
