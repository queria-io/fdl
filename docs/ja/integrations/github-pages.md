---
title: GitHub Pages
---

GitHub Pages で小規模なサイトを公開できます。閲覧画面と全リリースが[容量と帯域幅の制限](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)に収まるか確認します。

## リポジトリのパスを含めて公開する

[コーヒーショップの例](/ja/guides/site)でタグ `1.0.0` を付けたら、例のホスト名とリポジトリ名を自分のものに置き換えます。

```sh
fdl export --site --tag 1.0.0 --base-url https://example.github.io/reports/coffee_shop/1.0.0/
```

Pages の配布用ディレクトリの直下に `coffee_shop/1.0.0/` を作り、`site/` の中身をコピーします。`reports/` はサイトの URL にすでに含まれています。以前のリリースも同じ[デプロイ用の成果物](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages)に残します。

公開したページを開き、その URL 配下の `dataset/datapackage.json` が JSON を返すことを確認します。参照先のデータファイルで[部分取得を試します](/ja/guides/share)。容量が足りなくなったらデータをオブジェクトストレージに置き、`--from` で閲覧画面を出力します。
