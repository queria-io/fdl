---
title: コマンド一覧
---

プロジェクトを操作するコマンドは [datapackage.json](/ja/reference/project) があるディレクトリで実行し、相対パスはそこを起点に指定します。

## fdl --version

インストール済みの CLI のバージョンを表示して終了します。プロジェクトの外でも実行できます。

## fdl self update

`fdl self update [VERSION]`

公式インストーラーで導入した FDL を更新します。バージョンを省略すると最新の安定版を取得します。以前のバージョンも指定できます。

```sh
fdl self update 1.2.0
```

チェックサムの検証に失敗した場合は、現在の実行ファイルを残して終了します。データセットやロックファイルは変更しません。依存データセットを更新するには `fdl update` を使います。

## fdl self uninstall

`fdl self uninstall`

公式インストーラーで導入した FDL 本体を削除します。プロジェクト、データ、ロックファイルは残ります。

どちらの `fdl self` コマンドもプロジェクトの外で実行できます。Homebrew で導入した場合は `brew upgrade fdl` または `brew uninstall fdl` を使います。手動で展開した場合は実行ファイルを自分で置き換えるか削除します。

## fdl init

`fdl init NAME` はデータセットと同名のディレクトリを作ります。同名のファイルやディレクトリがあると失敗します。

引数なしの `fdl init` は現在のディレクトリを使います。ディレクトリ名が[データセット名の規則](/ja/reference/project)に合わないときは、`fdl init --name sales_data` のように指定します。`--name` は現在のディレクトリでのみ使えます。

名前が無効な場合や `datapackage.json` がすでにある場合は、ファイルを変更せずに終了します。初期化すると次の 3 ファイルが揃います。

- `datapackage.json` にデータセット名、空の `resources` を記録します。
- `README.md` がなければ、データセット名を見出しにして作ります。既存の内容は変更しません。
- `.gitignore` がなければ作成し、`/.fdl/`、`/dist/`、`/site/` のうち未記載の行だけを末尾に追加します。既存の行は残します。

`"resources": []` の間は開発中の定義です。最初の入力リソースを追加するまで `$schema` を省略します。すぐに依存先をインストールして検索したり、[dbt からビルド](/ja/guides/dbt)したりできます。生成する[配布用の目録](/ja/spec/)にはテーブルが 1 件以上必要です。

### カタログプロジェクト

`fdl init NAME --catalog` は[データカタログ](/ja/concepts/catalogs)用のディレクトリを作ります。`datapackage.json` に `"profile": "data-package-catalog"` と空の `resources` を記録します。

### サンプルプロジェクト

`fdl init --example` は [coffee_shop/](/ja/getting-started) を作ります。入力 CSV 3 件と SQL モデル `main.sales` は登録済みです。付属のファイルを使うため通信は発生しません。`NAME` や `--name` とは併用できません。`coffee_shop` というファイルやディレクトリがすでにある場合は何も変更せずに終了します。空の間は下書きです。最初のリリースを追加すると Data Package 2.0 の `$schema` が設定されます。掲載対象が 0 件のカタログはビルドできません。

## fdl add

`fdl add PATH --table SCHEMA.TABLE [--type COLUMN=TYPE]...`

`datapackage.json` の `resources` に CSV を追加します。型を指定する列ごとに `--type` を繰り返します。指定した型と他の列の推論結果を `schema.fields` に記録します。テーブル名が重複すると失敗します。入力を変更するには既存の設定を編集します。

`fdl add URL`

カタログでは、配布用 `datapackage.json` の固定 HTTPS URL を指定します。FDL は `resources` にリリースごとの一意な別名、`profile`（`data-package`）、`format`（`json`）、`path`（URL）、`hash`（取得したファイルの SHA-256）を記録します。同じリリースを同じ内容で再度追加しても重複しません。データセット名とバージョンが同じで URL やハッシュが異なる場合は失敗します。

## fdl build

カタログでは `fdl build` が `resources` の参照先とハッシュを検証し、各配布先の `name` と `version` から [DCAT 3 の一覧](/ja/spec/catalog)を生成します。結果をローカルにコミットし、`dist/catalog.jsonld` に出力します。

### データセットのビルド

`fdl build [--no-profile] [--no-index]`

`run`、`test`、`commit` を順に実行します。成功すると新しいコミット ID を表示し、ローカルでは `dist/` を更新します。失敗しても前のコミットは残ります。[リモートストレージ](/ja/reference/storage)にデータを書き込む場合も、この操作では配布しません。

### dbt

`fdl build --dbt --select SELECTOR --table SCHEMA.TABLE [--full-refresh] [--no-profile] [--no-index]`

指定した範囲で [dbt のビルド](/ja/guides/dbt) を実行します。リリースに含めるテーブルごとに `--table` を繰り返します。すべての出力が今回のビルドに成功したテーブルやビューに対応する必要があります。出力の欠落、名前の衝突、テスト失敗があれば、データセットを一部でも置き換える前に停止します。

## fdl run

`fdl run [--dbt --select SELECTOR --table SCHEMA.TABLE [--full-refresh]]`

入力と依存先を確認し、CSV の取り込みと SQL モデルの実行で DuckLake の作業用テーブルを更新します。再実行時は定義済みの列型を使います。dbt の対象は [build](#fdl-build) と同じ方法で指定します。コミットは作りません。

## fdl test

作業中のテーブルを列定義と照合し、対象の dbt テストを実行します。失敗したテーブルと理由を表示します。テストだけではコミットも配布も行いません。

## fdl docs

- `fdl docs init [SCHEMA.TABLE]` は作業中のテーブル（なければ現在のコミット）から、未作成の [説明ファイル](/ja/guides/metadata)を生成します。既存のコメントや dbt の説明を利用し、手書きの定義を上書きしません。
- `fdl docs validate` はテーブル名、列名、説明の重複や矛盾を確認します。データの集計は行いません。

## fdl profile

現在のデータから[統計とサンプル行](/ja/reference/profiles)を生成します。結果は次のコミットまで作業中のデータとして保存します。

## fdl index

設定済みの検索索引を作業中のデータから生成します。設定がなければ何も生成しません。索引の対象は削除を反映した行です。

## fdl commit

`fdl commit [-m MESSAGE] [--no-profile] [--no-index]`

現在のデータと説明を検証し、Iceberg メタデータと参照先を含めて保存します。成功すると ID を表示し、現在のコミットとローカルの `dist/` を更新します。入力やモデルを変更した場合は先に `fdl run` を実行します。説明だけの変更には再実行は不要です。

有効なテスト結果を再利用し、不足した検証を実行します。既定では統計と設定済みの索引を含め、再利用できない分を生成します。`--no-profile` は統計とサンプル行を、`--no-index` は索引を既存分も含めて今回のコミットから除外します。必須の検証は省略できません。

## fdl status

作業中のデータ、説明、統計、索引に未保存の変更があるかを表示します。

## fdl diff

`fdl diff [ID]` は作業中の状態を指定したコミットと比較します。省略時は現在のコミットと比較します。

## fdl log

コミット ID、メッセージ、タグを一覧表示します。

## fdl restore

`fdl restore ID` は指定したコミットのデータ、説明、統計、索引を作業領域に戻します。未保存の変更があれば停止します。元の CSV、SQL、設定ファイルや履歴は書き換えません。復元結果を残すには `fdl commit` を実行します。

## fdl tag

`fdl tag VERSION [--commit ID]`

[バージョン名](/ja/reference/project)を一つのコミットに付けます。ID の省略時は現在のコミットを選びます。同じ名前を別のコミットには付け直せません。データや `dist/datapackage.json` は変更しません。

## fdl preview

`fdl preview [--commit ID]`

`--commit` で保存済みの[コミット](/ja/concepts/versioning)を指定できます。指定した ID が見つからない場合は停止します。

カタログプロジェクトでは、選んだコミットに含まれるデータセットの一覧をブラウザーで確認できます。以下はデータセットプロジェクトの動作です。

表示項目と SQL の制約は[データセットのカタログ](/ja/reference/catalog)を参照してください。

ローカル Web サーバーを起動し、同じ端末から開ける URL を表示します。ブラウザーで指定したコミット（既定は現在のコミット）のテーブル（`schema.table`）とインストール済みの依存先（`alias.schema.table`）に対して読み取り専用の SQL を実行できます。依存先だけを読む場合はビルド不要です。Ctrl+C で停止します。DuckDB を使う場合は[拡張でリリースを直接開きます](/ja/integrations/duckdb)。

## fdl export --site

カタログでは `fdl export --site` が現在のコミットから `site/index.html` と `site/catalog.jsonld` を生成します。タグは不要です。データのコピーやアップロード、登録は行いません。

### データセットの出力

`fdl export --site [--tag VERSION] [--base-url URL]`

`fdl export --site --from URL`

ローカル出力では [publish](#fdl-publish) と同じ規則でタグを選び、配布用の `version` を記録します。

`fdl preview` と同じ画面を[静的サイト](/ja/guides/site)として `site/` に出力します。ビルド、サーバーの起動、アップロードは行いません。

- `--base-url` には末尾が `/` の公開先 HTTPS URL を指定します。ローカルのリリースを同梱し、Iceberg の参照先を公開先の `dataset/` 配下に合わせ、影響を受けるハッシュを再計算します。ローカルパスが残る場合は失敗します。公開先を変える場合は再出力します。
- 追加オプションがない場合は、選択したコミットを `site/dataset/` に同梱します。ビューアーは固定したスナップショットの参照先をサイト内の相対パスに対応付けます。元の `dist/` は変更しません。必要なファイルを同梱できなければ失敗します。
- `--from` には配布済みの目録の HTTPS URL を指定します。目録の URL と SHA-256 を固定し、データファイルはコピーしません。認証情報や署名付き URL は受け付けません。

生成と検証に成功した場合だけ、既存の出力を置き換えます。空でないディレクトリには、FDL が生成したと確認できる場合だけ書き込みます。

## レジストリの選択

名前でデータセットを指定するときは[接続先の設定](/ja/reference/configuration)を使います。コマンドごとに `--registry URL` で指定できます。パスや URL の直接指定にはレジストリを使いません。

### fdl config

```text
fdl config set KEY URL
fdl config get KEY
fdl config unset KEY
```

キーには `registry` または `@HANDLE:registry` を指定します。順にユーザー設定の保存、適用される接続先の表示、設定の削除を行います。

## fdl push

`fdl push [REMOTE]`

開発用の [Repository](/ja/spec/storage) に、現在のコミットとそこからたどれる履歴を同期します。CSV や SQL などの開発用ソースは別途管理します。未承認のデータも含まれるため、開発チーム専用の保存先を指定します。作業中の変更とローカルのタグは送りません。配布先やレジストリの状態は変わりません。

`REMOTE` は開発用リポジトリのパスまたは URL です。初回の `push` または `pull` に成功すると、既定の保存先が未設定の場合に限りその値を記録します。保存先が未設定で引数もない場合や、履歴が分岐している場合は停止します。

## fdl pull

`fdl pull [REMOTE]`

開発用リポジトリの履歴を取得し、手元のコミットから続く変更だけを取り込みます。未保存の変更や履歴の分岐がある場合は停止します。インストール済みの依存先を更新するには [fdl update](#fdl-update) を使います。

## fdl publish

`fdl publish PREFIX [--tag VERSION] [--no-latest]`

タグで選んだコミットから[リリースを配布](/ja/guides/share)します。`PREFIX` はデータセット名まで含む配布先です。`--tag` の省略時は現在のコミットにタグが一つだけあれば使い、それ以外は停止します。

`PREFIX/versions/VERSION/datapackage.json` にバージョンを記録し、最後に `PREFIX/latest` を更新します。過去のバージョンを追加するときは `--no-latest` で更新を省きます。内容の異なる既存のリリースは上書きできません。アクセス権や登録情報は変更しません。

## fdl registry publish

`fdl registry publish @HANDLE/NAME --from HTTPS_DESCRIPTOR [--registry URL]`

配布先にあるリリースを [レジストリに登録](/ja/guides/registry)します。公開者の権限と、プロジェクトと配布先のデータセット名の一致、配布先の `version` が有効であることを確認します。検証した URL とハッシュを一括で登録します。同じ登録は再試行できます。登録済みのバージョンで URL やハッシュが異なる場合は失敗します。

`fdl registry publish @HANDLE --from CATALOG_URL [--registry URL]`

公開者名だけを指定すると、公開済みの `catalog.jsonld` の HTTPS URL を登録し、今後の追加分も含めて定期的な同期を許可します。同期に対応するレジストリで使えます。どちらの形式も[接続先の設定](/ja/reference/configuration)がなければ [Queria](/ja/integrations/queria) を使います。

## fdl clone

`fdl clone --repository REMOTE DIRECTORY`

新しいディレクトリに開発用の履歴を取得し、`REMOTE` を `push` と `pull` の既定の保存先にします。

`fdl clone DESCRIPTOR DIRECTORY [--registry URL]`

新しいディレクトリを作り、プロジェクトを初期化します。ディレクトリ名はデータセット名の規則に従います。既存のディレクトリは使えません。指定したリリースを元のデータセット名でインストールし、ロックファイルに記録します。公開者の開発プロジェクトは複製しません。リモートデータのオフライン利用は保証しません。

## fdl install

`fdl install DESCRIPTOR --as ALIAS [--registry URL]`

ローカルの目録または HTTPS URL に未使用の SQL 名を付けます。依存関係を検証し、ローカルのファイルは検証後にハッシュ単位で `.fdl/` に保持します。選択結果を [datapackage.lock](/ja/spec/lock) に記録します。

`install`、`clone`、`update` の `DESCRIPTOR` には `@HANDLE/NAME@VERSION` も指定できます。設定したレジストリで指定のバージョンを解決し、登録済みのハッシュと目録を照合してからロックを変更します。

## fdl update

`fdl update ALIAS --from DESCRIPTOR [--registry URL]`

指定した依存先を更新します。未登録の名前を指定すると失敗します。他の直接依存のバージョンは変わりません。[依存関係の管理](/ja/guides/dependencies) を参照してください。

## 終了ステータス

成功時は 0、失敗時は 0 以外を返し、原因を標準エラーに出力します。設定不備、入力不足、未対応の機能、アクセス拒否、整合性エラー、配布先の競合を区別します。検索の失敗を 0 件として扱うことはありません。

## Rust コアと CLI

FDL のコアと公式の `fdl` コマンドは Rust で実装しています。CLI は引数の解釈、結果の表示、終了ステータスを担当します。コアはデータセット定義の検証、依存関係の解決、配布物の整合性確認を担当します。コアの処理は CLI を起動せずに呼び出せます。

他の言語から読み取るときは、[データセットの配布形式](/ja/spec/) と [ロックファイル](/ja/spec/lock) の仕様に従います。Python や JavaScript からファイルを直接読む場合も、例えば `geo.main.places` は、新しいリリースが公開された後も CLI と同じ固定済みのリリースを参照します。
