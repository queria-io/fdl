---
title: レジストリに公開する
---

[レジストリ](/ja/concepts/registries)に公開すると、利用者は[カタログ](/ja/concepts/catalogs)でデータセットを見つけ、`example/coffee_shop@1.0.0` のように名前とバージョンを指定して取得できます。

[タグを付けた](/ja/guides/publish) `coffee_shop` のバージョン `1.0.0` を使います。公開前にテーブル、添付ファイル、ライセンスを確認し、以下の `example` は自分の公開者名に置き換えてください。

## queria.io に公開する

`coffee_shop/` で、公開者名に適用される[接続先](/ja/reference/configuration)を確認します。

```sh
fdl config get example:registry
```

初期設定は `https://queria.io` です。公開権限のあるアカウントで認証し、次のコマンドを実行します。

```sh
fdl publish example/coffee_shop --tag 1.0.0
```

`--tag` で選んだリリースだけを送ります。開発履歴は送りません。公開済みのバージョンを別の内容で上書きすることはできません。

- 直接公開できる場合は、レジストリがリリースを検証し、カタログに掲載します。
- `pending` とレジストリのコミット ID が返った場合はレビュー待ちです。承認後、変更が `main` に取り込まれ、配信が済むと掲載されます。

すでに自分のサイトで配布している場合は、データを移さずに [queria.io に固定 URL を登録](/ja/integrations/queria)することもできます。

## 別のプロジェクトから確認する

掲載後、空のディレクトリで公開した版を取得します。バージョンはデータセット名の後に `@` を付けて指定します。

```sh
fdl install example/coffee_shop@1.0.0
fdl preview
```

表示された URL を開き、SQL エディターで次のクエリを実行します。

```sql
SELECT product, revenue FROM coffee_shop.main.sales ORDER BY revenue DESC;
```

サンプルでは 2 件の売上が返ります。Ctrl+C でプレビューを終了し、[datapackage.lock](/ja/spec/lock) でバージョンと参照先を確認します。

別のサービスに公開する場合は、`fdl publish` と `fdl install` の両方に `--registry https://registry.example.org` を付けます。URL は実際の接続先に置き換えてください。

## 静的ファイルでレジストリを運営する

静的レジストリでは、手元で掲載内容を更新し、配信用のファイルを HTTPS で公開します。公開用の API や CI は不要です。

### レジストリを作る

`coffee_shop/` の親ディレクトリで実行します。URL は実際の配信先に置き換えます。新しくできる `registry/` は、データセットとは別の非公開リポジトリです。

```sh
fdl init registry --registry https://registry.example.org
```

### データセットを追加する

データセット側から `--repository` でレジストリの作業コピーを指定します。`--registry` とは併用できません。

```sh
cd coffee_shop
fdl publish example/coffee_shop --tag 1.0.0 --repository ../registry
```

掲載情報とリリースへの参照が `registry/` の現在のブランチ（ここでは `main`）にコミットされます。まだ外部には配信されません。

### 配信用のファイルを作る

レジストリ側の最新の `main` で実行します。出力先には専用の空ディレクトリを使います。

```sh
cd ../registry
fdl export --registry --output ../public
```

```text
public/
├── datapackage.json              # データセット一覧
└── example/coffee_shop/
    ├── datapackage.json          # バージョン一覧
    └── versions/1.0.0/
        ├── datapackage.json      # このバージョンのテーブル一覧
        ├── profiles/  # 統計を含む場合
        └── tables/
```

### HTTPS で配信する

`public/` の中身だけを配信します。非公開の領域でリリース、バージョン一覧、親カタログ、ルートの順に準備します。最新の `main` のコミット ID と配信先の世代が変わっていないことを確認し、[全体を一度に切り替えます](/ja/spec/registry)。

別の空のディレクトリで、配信先を指定して取得します。

```sh
fdl install example/coffee_shop@1.0.0 --registry https://registry.example.org
```

FDL は[バージョン一覧](/ja/reference/registry-api)を直接開きます。この例では `/example/coffee_shop/datapackage.json` の `1.0.0` が `versions/1.0.0/datapackage.json` を指します。

## チームで公開前にレビューする場合

自治体で担当者がデータを提出し、管理者が確認する例です。FDL はブランチとマージを扱います。レビューと書き込み権限は運営者が管理します。

### 管理者が共有先を用意する

レジストリの初期化後、データセットを追加する前に `registry/` の `main` で `fdl push REMOTE` を実行します。`REMOTE` は非公開の共有先に置き換えます。

- 担当者は自分の提案ブランチだけに書き込めます。
- 管理者はレビュー後に共有先の `main` を更新します。承認を必須にする場合は、承認記録を確認するジョブだけに更新を許可します。
- 公開先には配信用 CI だけが書き込めます。提案ブランチのジョブには配信用の認証情報を渡しません。

### 担当者が提案を送る

担当者の端末で、`coffee_shop/` の親ディレクトリから始めます。

```sh
fdl clone --repository REMOTE registry
cd registry
fdl branch coffee-1
cd ../coffee_shop
fdl publish example/coffee_shop --tag 1.0.0 --repository ../registry
cd ../registry
fdl push
```

### 管理者がレビューして統合する

管理者は自分の `registry/` で提案を取得し、対象のファイルとライセンスを確認します。

```sh
fdl pull --branch coffee-1
```

手動レビューでは管理者が次の操作を行います。承認を必須にする場合は、対象リポジトリ、統合先、提案のコミット ID を承認記録と照合したジョブだけが実行します。ID が変わったら再度レビューします。

```sh
fdl switch main
fdl pull
fdl merge coffee-1
fdl push
```

別々のデータセットへの変更は自動で統合されます。同じデータセットへの変更が異なる場合は、マージが停止します。

配信用 CI は承認済みの最新の `main` から `fdl export --registry --output ../public` でファイルを生成します。配信は一度に 1 件ずつ行い、切り替え直前に `main` や配信先が変わっていたら、最新の状態からやり直します。
