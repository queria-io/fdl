---
title: コマンド一覧
---

プロジェクトを操作するコマンドは [datapackage.json](/ja/reference/project) があるディレクトリで実行し、相対パスはそこを起点に指定します。

## fdl --version

インストール済みの CLI のバージョンを表示して終了します。プロジェクトの外でも実行できます。

## fdl self update

`fdl self update [VERSION]`

公式インストーラーで導入した FDL 本体を更新します。バージョンを省略すると最新の安定バージョンを取得します。以前のバージョンに戻す場合も、次のようにバージョンを指定します。

```sh
fdl self update 1.2.0
```

チェックサムの検証に失敗した場合は、現在の実行ファイルを残して終了します。データセットやロックファイルは変更しません。依存データセットを更新するには `fdl update` を使います。

## fdl self uninstall

`fdl self uninstall`

公式インストーラーで導入した FDL 本体を削除します。プロジェクト、データ、ロックファイルは残ります。

どちらの `fdl self` コマンドもプロジェクトの外で実行できます。Homebrew で導入した場合は `brew upgrade fdl` または `brew uninstall fdl` を使います。手動で展開した場合は実行ファイルを自分で置き換えるか削除します。

## fdl init

`fdl init NAME` は、データセット名と同じ名前のディレクトリを新しく作ります。同名のファイルやディレクトリがある場合は失敗します。

`fdl init` は現在のディレクトリを使います。ディレクトリ名が[データセット名の規則](/ja/reference/project)に合わない場合は、`fdl init --name sales_data` のように名前を指定します。`--name` は現在のディレクトリを使う場合に限り指定できます。

名前が無効な場合や `datapackage.json` がすでにある場合は、ファイルを変更せずに終了します。初期化すると次の 3 ファイルが揃います。

- `datapackage.json` にデータセット名、バージョン `1.0.0`、空の `resources` を記録します。
- `README.md` がなければ、データセット名を見出しにして作ります。既存の内容は変更しません。
- `.gitignore` がなければ作成し、`/.fdl/`、`/dist/`、`/site/` のうち未記載の行だけを末尾に追加します。既存の行は残します。

`"resources": []` の間は開発中の定義です。最初の入力リソースを追加するまで `$schema` を省略します。すぐに依存先をインストールして検索したり、[dbt からビルド](/ja/guides/dbt)したりできます。生成する[配布用の目録](/ja/spec/)には表が 1 件以上必要です。

### サンプルプロジェクト

`fdl init --example` はバージョン `1.0.0` の [coffee_shop/](/ja/getting-started) を作ります。CSV の表 3 件と SQL モデル `main.sales` は登録済みです。付属のファイルを使うため通信は発生しません。`NAME` や `--name` とは併用できません。`coffee_shop` というファイルやディレクトリがすでにある場合は何も変更せずに終了します。

## fdl add

`fdl add PATH --table SCHEMA.TABLE [--type COLUMN=TYPE]...`

`datapackage.json` の `resources` に CSV を追加します。型を指定する列ごとに `--type` を繰り返します。指定した型と他の列の推論結果を `schema.fields` に記録します。表名が重複すると失敗します。入力を変更するには既存の設定を編集します。

## fdl build

DuckDB から DuckLake の表を作成・更新します。完了時のスナップショットを固定し、Iceberg 形式の配布物を準備します。配布先に依存するパスは配布時に確定します。

[表ごとの説明](/ja/guides/metadata) がある場合は配布用の目録に統合します。定義が矛盾するとビルドを停止します。

入力と固定した依存関係を検査します。すべての表を検証してから前回の成果物を置き換えます。ローカル出力には `dist/` を使います。[リモート出力](/ja/reference/storage) では配布先にデータを直接書き込めます。失敗時には前回の結果が残ります。再ビルドには記録済みの型を使います。

### dbt

`fdl build --dbt --select SELECTOR --table SCHEMA.TABLE [--full-refresh]`

指定した範囲で [dbt のビルド](/ja/guides/dbt) を実行します。リリースに含める表ごとに `--table` を繰り返します。すべての出力が今回のビルドに成功した表やビューに対応する必要があります。出力の欠落、名前の衝突、テスト失敗があれば、データセットを一部でも置き換える前に停止します。

## fdl preview

表示項目と SQL の制約は[データセットのカタログ](/ja/reference/catalog)を参照してください。

ローカル Web サーバーを起動し、同じ端末から開ける URL を表示します。ブラウザーで最後に成功したビルドの表（`schema.table`）とインストール済みの依存先（`alias.schema.table`）に対して読み取り専用の SQL を実行できます。依存先だけを読む場合はビルド不要です。Ctrl+C で停止します。DuckDB を使う場合は[拡張でリリースを直接開きます](/ja/integrations/duckdb)。

## fdl export --site

`fdl export --site [--base-url URL | --from URL]`

`fdl preview` と同じ画面を[静的サイト](/ja/guides/site)として `site/` に出力します。ビルド、サーバーの起動、アップロードは行いません。

- `--base-url` には末尾が `/` の公開先 HTTPS URL を指定します。ローカルのリリースを同梱し、Iceberg の参照先を公開先の `dataset/` 配下に合わせ、影響を受けるハッシュを再計算します。ローカルパスが残る場合は失敗します。公開先を変える場合は再出力します。
- 追加オプションがない場合は、最後に成功したローカルビルドを `site/dataset/` に同梱します。ビューアーは固定したスナップショットの参照先をサイト内の相対パスに対応付けます。元の `dist/` は変更しません。必要なファイルを同梱できなければ失敗します。
- `--from` には配布済みの目録の HTTPS URL を指定します。目録の URL と SHA-256 を固定し、データファイルはコピーしません。認証情報や署名付き URL は受け付けません。

既存の出力を置き換えるのは、生成と検証が成功したときだけです。FDL が生成したと確認できない空でないディレクトリには書き込みません。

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

`fdl push PREFIX`

検証済みの成果物を `PREFIX/VERSION/` に配布します。配布先に同じ内容のファイルがあることを検証できた場合は再転送しません。配布先にはデータセット名のディレクトリまで含めます。内容が同じなら再試行できます。内容が異なる場合は新しいバージョンが必要です。権限やレジストリの登録は変わりません。[配布手順](/ja/guides/share) を参照してください。

`fdl push @HANDLE/NAME --from HTTPS_DESCRIPTOR [--registry URL]`

配布先にあるリリースを [レジストリに登録](/ja/guides/registry)します。公開者の権限と、プロジェクトと配布先の目録で名前とバージョンが一致することを確認します。検証した URL とハッシュを一括で登録します。同じ登録は再試行できます。登録済みのバージョンで URL やハッシュが異なる場合は失敗します。

## fdl clone

`fdl clone DESCRIPTOR DIRECTORY [--registry URL]`

データセット名として使える名前のディレクトリを新しく作り、そこでプロジェクトを初期化します。指定したリリースを元のデータセット名でインストールし、ロックファイルに固定します。既存のディレクトリには作成できません。公開者の開発プロジェクトは複製しません。リモートデータのオフライン利用は保証しません。

## fdl install

`fdl install DESCRIPTOR --as ALIAS [--registry URL]`

ローカルの目録または HTTPS URL に未使用の SQL 名を付けます。依存関係を検証し、ローカルのファイルは検証後にハッシュ単位で `.fdl/` に保持します。選択結果を [datapackage.lock](/ja/spec/lock) に記録します。

`install`、`clone`、`update` の `DESCRIPTOR` には `@HANDLE/NAME@VERSION` も指定できます。設定したレジストリで指定のバージョンを解決し、登録済みのハッシュと目録を照合してからロックを変更します。

## fdl update

`fdl update ALIAS --from DESCRIPTOR [--registry URL]`

指定した依存先を明示的に変更します。未登録の名前を指定すると失敗します。他の直接依存のバージョンは維持します。[依存関係の管理](/ja/guides/dependencies) を参照してください。

## 終了ステータス

成功時は 0、失敗時は 0 以外を返し、原因を標準エラーに出力します。設定不備、入力不足、未対応の機能、アクセス拒否、整合性エラー、配布先の競合を区別します。検索の失敗を 0 件として扱うことはありません。

## Rust コアと CLI

FDL のコアと公式の `fdl` コマンドは Rust で実装しています。CLI は引数の解釈、結果の表示、終了ステータスを担当します。コアはデータセット定義の検証、依存関係の解決、配布物の整合性確認を担当します。コアの処理は CLI を起動せずに呼び出せます。

他の言語から読み取るときは、[データセットの配布形式](/ja/spec/) と [ロックファイル](/ja/spec/lock) の仕様に従います。Python や JavaScript からファイルを直接読む場合も、例えば `geo.main.places` は、新しいリリースが公開された後も CLI と同じ固定済みのリリースを参照します。
