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

`"resources": []` の間は開発中の定義です。最初の入力リソースを追加するまで `$schema` を省略します。この状態でも依存先をインストールして検索できます。生成する[配布用の目録](/ja/spec/)にはテーブルが 1 件以上必要です。

### サンプルプロジェクト

`fdl init --example` は [coffee_shop/](/ja/getting-started) を作ります。集計済みの `data/sales.csv` を含む CSV 4 件が登録済みです。付属のファイルを使うため通信は発生しません。`NAME` や `--name` とは併用できません。`coffee_shop` というファイルやディレクトリがすでにある場合は何も変更せずに終了します。

## fdl add

`fdl add PATH --table SCHEMA.TABLE [--type COLUMN=TYPE]...`

`datapackage.json` の `resources` に CSV または Parquet ファイルを追加します。型を指定する列ごとに `--type` を繰り返します。指定した型と他の列の推論結果を `schema.fields` に記録します。テーブル名が重複すると失敗します。入力を変更するには既存の設定を編集します。

## fdl build

`fdl build [--no-profile] [--no-index]`

依存先を確認し、`fdl:scripts` に `build` があれば `fdl run build` と同じ方法で一度だけ実行します。次に `resources` に指定した CSV や Parquet を取り込み、列と型を検証してコミットします。成功すると ID を表示し、`dist/` を更新します。失敗時は前のコミットと出力が残ります。配布は行いません。

## fdl run

`fdl run NAME`

開発用の [`fdl:scripts`](/ja/reference/project#fdlscripts) から指定したコマンドだけをプロジェクトのルートで実行します。名前の省略、未定義の名前、コマンドの失敗はエラーです。`clone`、`install`、`update`、`preview`、`publish` はスクリプトを実行しません。FDL は取り込みやコミットを行いません。

例えば `fdl run build` はファイルの生成まで、`fdl build` は生成からコミットまでを行います。通常は `fdl build` だけで十分です。[外部ツールの使い方](/ja/guides/scripts)を参照してください。

## fdl test

定義済みのファイルとスキーマを照合し、失敗したテーブルと理由を表示します。コミットは作りません。プロジェクト独自の `test` スクリプトを実行する場合は `fdl run test` を使います。

## fdl docs

- `fdl docs init [SCHEMA.TABLE]` は作業中のテーブル（なければ現在のコミット）から、未作成の [説明ファイル](/ja/guides/metadata)を生成します。既存のコメントを利用し、手書きの定義を上書きしません。
- `fdl docs validate` はテーブル名、列名、説明の重複や矛盾を確認します。データの集計は行いません。

## fdl profile

現在のデータから[統計とサンプル行](/ja/reference/profiles)を生成します。結果は次のコミットまで作業中のデータとして保存します。

## fdl index

設定済みの検索索引を作業中のデータから生成します。設定がなければ何も生成しません。索引の対象は削除を反映した行です。

## fdl commit

`fdl commit [-m MESSAGE] [--no-profile] [--no-index]`

現在のデータと説明を検証し、Iceberg メタデータと参照先を含めて保存します。成功すると ID を表示し、現在のコミットとローカルの `dist/` を更新します。外部コマンドは実行せず、変更された入力ファイルを取り込んで検証します。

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

表示項目と SQL の制約は[データセットのカタログ](/ja/reference/catalog)を参照してください。

ローカル Web サーバーを起動し、同じ端末から開ける URL を表示します。ブラウザーで指定したコミット（既定は現在のコミット）のテーブル（`schema.table`）とインストール済みの依存先（`alias.schema.table`）に対して読み取り専用の SQL を実行できます。依存先だけを読む場合はビルド不要です。Ctrl+C で停止します。DuckDB を使う場合は[拡張でリリースを直接開きます](/ja/integrations/duckdb)。

## fdl export --site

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

タグを指定してコミットを配布します。`--tag` を省略できるのは、現在のコミットにタグが一つだけある場合です。

### レジストリに公開する

`fdl publish @HANDLE/NAME [--tag VERSION] [--registry URL]`

既定の公開先は [queria.io](/ja/integrations/queria) です。[公開先を変更](/ja/reference/configuration)することもできます。`HANDLE` の公開権限が必要です。`NAME` はデータセット名と一致させます。

配布用ファイルの転送方法はサービスごとに異なります。レジストリが検証を終えると、[リリースがカタログに載ります](/ja/guides/registry)。同じ内容で再試行できます。既存のバージョンは上書きできません。

### 静的レジストリを生成する

`fdl publish @HANDLE/NAME --registry URL --output DIR [--tag VERSION]`

```sh
fdl publish @example/coffee_shop --tag 1.0.0 --registry https://registry.example.org --output ../registry
```

`--output` は専用のローカルディレクトリにリリースと[一覧ファイル](/ja/reference/registry-api)を生成します。公開先のオリジンを `--registry` で必ず指定します。アップロードは行いません。

初回は空のディレクトリを用意します。更新時は既存のレジストリ全体を復元し、一度に一つのプロセスだけで書き込みます。公開者ごとに初回に生成した ID は以後も保持します。

CI などで配布用ファイルを配置し、バージョン一覧（`HANDLE/NAME/datapackage.json`）、親カタログ、ルートの順に公開します。バージョンの追加や撤回でも、変更したファイルを参照するハッシュをルートまで更新します。

### ストレージに直接配布する

`fdl publish PREFIX [--tag VERSION] [--no-latest]`

[配布先](/ja/guides/share)の `PREFIX` にはデータセット名まで含めます。レジストリのカタログには載りません。

`PREFIX/versions/VERSION/datapackage.json` にバージョンを記録し、最後に `PREFIX/latest` を更新します。過去のバージョンを追加するときは `--no-latest` で更新を省きます。内容の異なる既存のリリースは上書きできません。アクセス権や登録情報は変更しません。

## fdl clone

`fdl clone --repository REMOTE DIRECTORY`

新しいディレクトリに開発用の履歴を取得し、`REMOTE` を `push` と `pull` の既定の保存先にします。

`fdl clone DESCRIPTOR DIRECTORY [--registry URL]`

新しいディレクトリを作り、プロジェクトを初期化します。ディレクトリ名はデータセット名の規則に従います。既存のディレクトリは使えません。指定したリリースを元のデータセット名でインストールし、ロックファイルに記録します。公開者の開発プロジェクトは複製しません。リモートデータのオフライン利用は保証しません。

## fdl install

`fdl install DESCRIPTOR --as ALIAS [--registry URL]`

ローカルの目録または HTTPS URL に未使用の SQL 名を付けます。依存関係を検証し、ローカルのファイルは検証後にハッシュ単位で `.fdl/` に保持します。選択結果を [datapackage.lock](/ja/spec/lock) に記録します。

`install`、`clone`、`update` の `DESCRIPTOR` には `@HANDLE/NAME@VERSION` も指定できます。レジストリのバージョン一覧を直接取得し、登録済みのハッシュと目録を照合してからロックを変更します。

## fdl update

`fdl update ALIAS --from DESCRIPTOR [--registry URL]`

指定した依存先を更新します。未登録の名前を指定すると失敗します。他の直接依存のバージョンは変わりません。[依存関係の管理](/ja/guides/dependencies) を参照してください。

## 終了ステータス

成功時は 0、失敗時は 0 以外を返し、原因を標準エラーに出力します。設定不備、入力不足、未対応の機能、アクセス拒否、整合性エラー、配布先の競合を区別します。検索の失敗を 0 件として扱うことはありません。

## Rust コアと CLI

FDL のコアと公式の `fdl` コマンドは Rust で実装しています。CLI は引数の解釈、結果の表示、終了ステータスを担当します。コアはデータセット定義の検証、依存関係の解決、配布物の整合性確認を担当します。コアの処理は CLI を起動せずに呼び出せます。

他の言語から読み取るときは、[データセットの配布形式](/ja/spec/) と [ロックファイル](/ja/spec/lock) の仕様に従います。Python や JavaScript からファイルを直接読む場合も、例えば `geo.main.places` は、新しいリリースが公開された後も CLI と同じ固定済みのリリースを参照します。
