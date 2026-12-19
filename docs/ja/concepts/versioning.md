---
title: バージョン管理
---

データセットは、作業の区切りごとにコミットとして保存します。バージョンを付けるのは、配布するコミットを選んだときです。

| 操作 | 結果 |
| --- | --- |
| `fdl build` | データと説明を検証し、手元にコミットを保存します。 |
| `fdl tag 1.0.0` | 現在のコミットに `1.0.0` というタグを付けます。 |
| `fdl publish ../releases/coffee_shop --tag 1.0.0` | タグが指すコミットをリリースとして指定先に書き出します。 |

開発用の [datapackage.json](/ja/reference/project) では `version` を省略します。タグを付けても `dist/datapackage.json` は変わりません。配布用の `datapackage.json` に `"version": "1.0.0"` が入ります。

`fdl log` でコミット ID とタグを確認できます。一度付けたタグを別のコミットに移すことはできません。

## ブランチで変更を分ける

`fdl branch update-facilities` で現在のコミットからブランチを作り、そこで作業します。`fdl switch main` で戻り、`fdl merge update-facilities` で変更を取り込みます。

データセットの履歴が分岐した場合、FDL は行の変更を自動で統合せずに停止します。[レジストリ](/ja/concepts/registries)ではデータセット単位で掲載内容を比較し、別々のデータセットへの変更を統合できます。

## レビューしたコミットを配布する

自治体の施設一覧を例にします。担当者が `main` で[ビルド](/ja/concepts/storage)し、表示されたコミット ID を承認者に伝えます。以下では ID を `a1b2c3` とします。

チームだけがアクセスできるリポジトリを用意します。`fdl push` で現在のブランチの履歴を共有するため、開発履歴を閲覧できる人に権限を限定します。

```sh
fdl build
fdl push ../private/facilities
```

承認者は初回にリポジトリを複製し、指定されたコミットを開きます。

```sh
fdl clone --repository ../private/facilities review
cd review
fdl preview --commit a1b2c3
```

Ctrl+C でプレビューを終了し、承認記録に ID を残します。次回は `review/` で `fdl pull` を実行します。手元の履歴とリモートの履歴が分岐している場合は停止します。

`update-facilities` で作業した場合は、そのブランチで `fdl push` を実行します。承認者はプレビューの前に `fdl pull --branch update-facilities` で変更を取得し、そのブランチに切り替えます。

承認後、公開担当者は元のプロジェクトで確認済みの ID にタグを付け、[配布先に転送](/ja/guides/share)します。

```sh
fdl tag 2026-12 --commit a1b2c3
fdl publish ../releases/facilities --tag 2026-12
```

レビュー中に新しいコミットが増えても、`2026-12` は `a1b2c3` を指します。修正した場合は新しい ID をレビューし、別のタグを付けます。

## 過去の状態に戻す

内容を確認するだけなら `fdl preview --commit ID` を使います。過去の状態から編集を続けるには、`fdl log` で ID を調べて作業領域に復元します。

```sh
fdl restore a1b2c3
fdl diff
```

未保存の変更があると `fdl restore` は停止します。復元するのはデータ、説明、統計、索引です。元の CSV や設定ファイル、履歴は変わりません。差分を確認し、復元した状態を残すには `fdl commit` を実行します。

## 後から統計を追加する

```sh
fdl build --no-profile
fdl tag 1.0.0
fdl profile
fdl commit -m "Add profiles"
fdl tag 1.0.1
```

`fdl profile` は作業領域に統計を生成します。`fdl commit` は変更のないデータファイルを再利用し、統計を含む新しいコミットを作ります。`1.0.0` に統計は追加されません。索引も `fdl index` と `fdl commit` で同様に追加できます。

## 利用するバージョンを決める

`fdl install` は選んだバージョンと参照先を [datapackage.lock](/ja/spec/lock) に記録します。新しいリリースが出ても、使用中のバージョンは変わりません。

```sh
fdl install example/coffee_shop
fdl install example/coffee_shop@1.0.0 --as baseline
```

`fdl update coffee_shop` は `coffee_shop` だけをレジストリの既定のバージョンに更新します。`fdl update` は更新対象をまとめて更新します。どちらの場合も `baseline` は `1.0.0` のままです。

バージョンを明示した場合や URL、ローカルパスで取得した場合は、別名を指定しても更新をスキップします。固定したバージョンを変えるには [更新先を指定します](/ja/guides/dependencies)。

```sh
fdl update baseline --from example/coffee_shop@1.0.1
```

ロックファイルにデータ本体は含まれません。分析を再現するにはリリースも保存してください。取得できない場合、FDL は別のバージョンに切り替えずに停止します。
