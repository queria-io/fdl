---
title: 名前で使えるように公開する
description: 利用者に渡す URL を決め、レジストリの名前で同じ版を参照できることを確認します。
---

レジストリを使うと、利用者は `city/shop` のような短い名前を指定できます。すでに共有している URL も使えます。FDL に別途登録コマンドを実行する必要はありません。

## 先に公開 URL を決める

たとえば、管理するサイトの起点が `https://data.example.org/packages/` なら、`city/shop` は `https://data.example.org/packages/city/shop/` で配信します。同じ名前は同じデータセット ID に使い続けます。書き込み先のパスと公開 URL は別々に選べます。

表を用意したプロジェクトで、その URL で配るためのフォルダを作ります。パスと URL は自分のサイトに置き換えてください。

```sh
fdl host add ../site/city/shop --name web --url https://data.example.org/packages/city/shop/
fdl check
fdl publish --to web -m "First release"
```

ここまでで手元のフォルダに書き込まれます。HTTP の範囲指定に対応する配信サービスに配置してください。書き手の復旧記録は次のビルドのために保管し、外部からは読めないようにします。直接書き込む場合は [S3 互換ストレージ](/ja/publishing/hosts)、読み手を限定する場合は[認証](/ja/publishing/authentication)を参照してください。

## 利用者として確認する

配信後、同じ版を二通りの方法で取得し、コミット ID と目録 URL が一致することを確認します。

```sh
fdl url 1.0.0 --from https://data.example.org/packages/city/shop/
fdl url 1.0.0 --from city/shop --registry https://data.example.org/packages/
```

URL で読めて名前で失敗する場合は、起点とその下の 2 階層を確認します。レジストリを指定しない名前は既定で Queria に問い合わせます。手元への公開だけでは Queria に登録されません。詳しくは[名前の解決規則](/ja/spec/registry)を参照してください。
