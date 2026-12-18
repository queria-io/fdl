---
title: レジストリに公開する
---

データセットを[レジストリ](/ja/concepts/registries)に公開すると、[カタログ](/ja/concepts/catalogs)に自動で掲載されます。利用者は名前とバージョンを指定してインストールできます。

## サンプルを公開する

[Getting Started](/ja/getting-started) で `1.0.0` のタグを付けた `coffee_shop/` を使います。配布するテーブル、ファイル、ライセンスを確認します。公開権限のあるアカウントで認証し、`@example` を自分の公開者名に置き換えてください。[既定のレジストリ](/ja/reference/configuration)は [queria.io](/ja/integrations/queria) です。

```sh
fdl publish @example/coffee_shop --tag 1.0.0
```

FDL はタグを付けたリリースだけを送ります。レジストリはファイルを検証し、掲載情報とリリースへの固定参照を専用のリポジトリにコミットします。

- 直接公開する場合、サービスは `main` の先頭が想定したコミットのままなら更新します。
- レビューが必要な場合、サービスは非公開の提案ブランチに記録し、`pending` とコミット ID を返します。レビューとブランチの保護は運営者が管理します。`main` に反映されて配信が済んでからインストールしてください。

## 別のプロジェクトから確認する

```sh
fdl install @example/coffee_shop@1.0.0 --as cafe
fdl preview
```

表示された URL を開き、SQL エディターで次のクエリを実行します。確認後、ターミナルで Ctrl+C を押して終了します。

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC;
```

[datapackage.lock](/ja/spec/lock) で URL とハッシュを確認します。[依存先を更新](/ja/guides/dependencies)しても SQL の別名は `cafe` のままです。

## 別のレジストリを使う

公開 API があるサービスでは、`fdl publish` と `fdl install` の両方に `--registry https://registry.example.org` を付け、URL を接続先に置き換えます。[ストレージのパスに配布](/ja/guides/share)しただけでは、レジストリのカタログには載りません。

## 静的サイトでレジストリを運営する

個人で運営する場合は、次の例で `fdl branch coffee-1` を省きます。`fdl publish` の `--repository` で指定した作業コピーの `main` に直接コミットし、マージを省いて手元で `fdl export --registry --output ../public` を実行します。CI は不要です。

### 自治体で担当者と管理者を分ける例

非公開のリポジトリと公開用の配信先を分け、ストレージの書き込み権限を次のように設定します。

- 担当者は自分の提案ブランチに変更を送れます。共有の `main` と公開先には書き込めません。
- 管理者は提案を確認し、共有の `main` を更新できます。
- 配信用 CI だけが公開先に書き込めます。提案ブランチのジョブには配信用の認証情報を渡しません。

この例では管理者が手動でレビューします。承認を必須にする場合は、承認記録を確認するジョブだけに `main` の更新を許可します。

### レジストリを用意する

`coffee_shop/` の親ディレクトリで、レジストリ専用の非公開リポジトリを作ります。`main` の初期コミットには空のカタログがあります。続けて提案用のブランチを作り、切り替えます。

```sh
fdl init registry --registry https://registry.example.org
cd registry
fdl branch coffee-1
```

チームで運営する場合は、`fdl branch` の前に管理者が `fdl push REMOTE` で初期の `main` を非公開の共有先に送ります。ほかの担当者は `fdl clone --repository REMOTE registry` で作業コピーを取得します。

### 公開を提案する

データセット側でレジストリの作業コピーを指定します。`--repository` と `--registry` は併用できません。

```sh
cd ../coffee_shop
fdl publish @example/coffee_shop --tag 1.0.0 --repository ../registry
```

`coffee-1` に手元でコミットした段階では、まだ配信されません。運営者の手順に沿って、提案されたコミットのファイルとライセンスを確認します。FDL に承認コマンドはありません。

別の端末でレビューする場合は、レジストリ側の `coffee-1` で `fdl push` を実行し、チーム専用のリモートに提案を送ります。レビュー担当者は同じリモートを設定した作業コピーで `fdl pull --branch coffee-1` を実行します。`main` を変更せずに提案ブランチを取得して切り替えます。

### 承認後に統合する

レジストリ側で提案ブランチの先頭が承認済みのコミットと一致することを確認し、最新の `main` に統合します。レビュー後に提案のコミット ID が変わったら、もう一度内容を確認します。

```sh
cd ../registry
fdl switch main
fdl merge coffee-1
```

共有先がある場合は、`fdl switch main` の直後に `fdl pull` で最新の変更を取り込みます。

レジストリのマージでは共通の祖先と両ブランチを比較します。別々のデータセットへの変更は自動で統合し、カタログのハッシュを再計算します。同じデータセットを両方で変更した場合、内容が一致しなければ停止します。

### カタログを配信する

チームのリモートを使う場合は、統合後に `main` で `fdl push` を実行します。信頼できる CI で、承認済みの最新の `main` から配信用ファイルを生成します。出力専用の空ディレクトリを指定してください。

```sh
fdl export --registry --output ../public
```

```text
public/
├── datapackage.json              # データセット一覧
└── example/coffee_shop/
    ├── datapackage.json          # バージョン一覧
    └── versions/1.0.0/
        ├── datapackage.json      # このバージョンのテーブル一覧
        └── tables/
```

1. `../public/` の中身だけを配信します。リリースのファイル、バージョン一覧、親のカタログの順に配置し、ルートの `datapackage.json` を最後に更新します。バージョンの追加や公開停止でも、変更した一覧からルートまで参照先の `hash` を更新します。
2. `https://registry.example.org/example/coffee_shop/datapackage.json` を開きます。`1.0.0` の `path` が `versions/1.0.0/datapackage.json` を指すことを確認します。
3. 別のプロジェクトで次のコマンドを実行します。

```sh
fdl install @example/coffee_shop@1.0.0 --as cafe --registry https://registry.example.org
```

名前でインストールすると、FDL はバージョン一覧を直接開きます。公開者 ID、公開停止の有無、ハッシュを確認し、指定したリリースの `datapackage.json` を取得してハッシュを照合します。固定 URL やロックファイルからリリースを読むときは、どちらの一覧も不要です。
