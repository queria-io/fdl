---
title: コマンド一覧
---

相対パスはコマンドを実行したディレクトリが起点です。以下の書式では `[ ]` 内を省略できます。

| 目的 | 主なコマンド | 実行する場所 |
| --- | --- | --- |
| データを使う | [install](#fdl-install)、[duckdb](#fdl-duckdb)、[update](#fdl-update) | 分析やアプリのディレクトリ。初期化は不要です。 |
| データセットを作る | [add](#fdl-add)、[build](#fdl-build)、[preview](#fdl-preview) | 開発用の [datapackage.json](/ja/reference/project) があるディレクトリ |
| リリースを配布する | [tag](#fdl-tag)、[publish](#fdl-publish) | 配布するデータセットのプロジェクト |
| カタログを出力する | [export --registry](#fdl-export-registry) | レジストリ専用のリポジトリ |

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

### データセット

`fdl init NAME` はデータセットと同名のディレクトリを作ります。同名のファイルやディレクトリがあると失敗します。

引数なしの `fdl init` は現在のディレクトリを使います。ディレクトリ名が[データセット名の規則](/ja/reference/project)に合わないときは、`fdl init --name sales_data` のように指定します。`--name` は現在のディレクトリでのみ使えます。

名前が無効な場合や `datapackage.json` がすでにある場合は、ファイルを変更せずに終了します。初期化すると次の 3 ファイルが揃います。

- `datapackage.json` にデータセット名、空の `resources` を記録します。
- `README.md` がなければ、データセット名を見出しにして作ります。既存の内容は変更しません。
- `.gitignore` がなければ作成し、`/.fdl/`、`/dist/`、`/site/` のうち未記載の行だけを末尾に追加します。既存の行は残します。

`"resources": []` の間は開発中の定義です。最初の入力リソースを追加するまで `$schema` を省略します。この状態でも依存先をインストールして検索できます。生成する[配布用の目録](/ja/spec/)にはテーブルが 1 件以上必要です。

### サンプルプロジェクト

`fdl init --example` は [coffee_shop/](/ja/guides/create) を作ります。集計済みの `data/sales.csv` を含む CSV 4 件が登録済みです。付属のファイルを使うため通信は発生しません。`NAME` や `--name` とは併用できません。`coffee_shop` というファイルやディレクトリがすでにある場合は何も変更せずに終了します。

### レジストリ

`fdl init NAME --registry URL`

`NAME` に専用の非公開リポジトリを作り、空の初期コミットを `main` に保存します。`URL` は配信先の HTTPS オリジンです。初めて提案を作る前に、ハンドルごとに一つの公開者 ID を割り当てます。並行する提案や以後の更新でも同じ ID を使います。

## fdl add

`fdl add PATH --table SCHEMA.TABLE [--type COLUMN=TYPE]...`

`datapackage.json` の `resources` に CSV または Parquet ファイルを追加します。型を指定する列ごとに `--type` を繰り返します。指定した型と他の列の推論結果を `schema.fields` に記録します。テーブル名が重複すると失敗します。入力を変更するには既存の設定を編集します。

## fdl build

`fdl build [--no-profile] [--no-index]`

定義と依存先を確認し、`fdl:scripts` に `build` があれば一度だけ実行します。`resources` に指定した CSV や Parquet を取り込み、列、型、説明を検証してコミットします。成功すると ID を表示し、バージョンを付けずに `dist/` を更新します。配布は行いません。

既定では[統計とサンプル行](/ja/reference/profiles)、設定済みの検索索引も保存します。`--no-profile` は統計とサンプル行を、`--no-index` は索引を、生成済みのものも含めて今回のコミットから除外します。

失敗しても前のコミットと `dist/` は残ります。ただし、スクリプトが変更したファイルは元に戻りません。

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

スクリプトを実行せずに、変更された入力ファイルを取り込み、データと説明を検証します。`fdl restore` の直後は復元したスナップショットを使います。Iceberg メタデータと参照先を含めて保存し、成功すると ID を表示して `dist/` を更新します。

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

## fdl duckdb

`fdl duckdb [--ui]`

カレントディレクトリの `datapackage.lock` に記録されたデータセットを読み取り専用で接続し、DuckDB の対話シェルを開きます。SQL では `coffee_shop.main.sales` のように指定します。`--as cafe` でインストールした場合は `cafe.main.sales` です。

`--ui` を付けると、同じデータセットを [DuckDB UI](https://duckdb.org/docs/stable/core_extensions/ui) で開きます。SQL は手元の DuckDB が実行します。UI 拡張や画面の読み込みにはネットワーク接続が必要な場合があります。ターミナルで Ctrl+C を押すと終了します。

## fdl preview

`fdl preview [--commit ID]`

`--commit` で保存済みの[コミット](/ja/concepts/versioning)を指定できます。指定した ID が見つからない場合は停止します。

表示項目と SQL の制約は[データセットのカタログ](/ja/reference/catalog)を参照してください。

ローカル Web サーバーを起動し、同じ端末から開ける URL を表示します。ブラウザーで読み取り専用の SQL を実行できます。Ctrl+C で停止します。

- 現在のコミットまたは指定したコミットのテーブルは `main.sales` のように参照します。
- インストール済みのテーブルは `coffee_shop.main.sales` のように参照します。`datapackage.lock` だけで開けるため、ビルドは不要です。

インストール済みのテーブルを手元の DuckDB で分析するには [fdl duckdb](#fdl-duckdb) を使います。

## fdl export --site

`fdl export --site [--tag VERSION] [--base-url URL]`

`fdl export --site --from URL`

ローカル出力では [publish](#fdl-publish) と同じ規則でタグを選び、配布用の `version` を記録します。

`fdl preview` と同じ画面を[静的サイト](/ja/guides/site)として `site/` に出力します。ビルド、サーバーの起動、アップロードは行いません。プレビューで参照できる手元の依存先は同梱しません。

- `--base-url` には末尾が `/` の公開先 HTTPS URL を指定します。ローカルのリリースを同梱し、Iceberg の参照先を公開先の `dataset/` 配下に合わせ、影響を受けるハッシュを再計算します。ローカルパスが残る場合は失敗します。公開先を変える場合は再出力します。
- 追加オプションがない場合は、選択したコミットを `site/dataset/` に同梱します。ビューアーは固定したスナップショットの参照先をサイト内の相対パスに対応付けます。元の `dist/` は変更しません。必要なファイルを同梱できなければ失敗します。
- `--from` には配布済みの目録の HTTPS URL を指定します。目録の URL と SHA-256 を固定し、データファイルはコピーしません。認証情報や署名付き URL は受け付けません。`--tag`、`--base-url` とは併用できません。

生成と検証に成功した場合だけ、既存の出力を置き換えます。空でないディレクトリには、FDL が生成したと確認できる場合だけ書き込みます。

## レジストリの選択

名前でデータセットを指定するときは[接続先の設定](/ja/reference/configuration)を使います。コマンドごとに `--registry URL` で指定できます。目録のパスや URL を直接指定した場合や、`--repository DIR` で手元のレジストリに追加する場合は、この設定を使いません。

### fdl config

```text
fdl config set KEY URL
fdl config get KEY
fdl config unset KEY
```

キーには `registry` または `HANDLE:registry` を指定します。順にユーザー設定の保存、適用される接続先の表示、設定の削除を行います。

## fdl branch

`fdl branch NAME`

現在のコミットからブランチを作成し、そのブランチに切り替えます。データセットとレジストリの両方で使えます。名前は英数字で始め、英数字と `_`、`-` だけを使います。

## fdl switch

`fdl switch NAME`

既存のブランチに切り替えます。

## fdl merge

`fdl merge NAME`

指定したブランチを現在のブランチに統合します。

- データセットでは、現在の履歴の続きだけを取り込めます（fast-forward）。
- レジストリでは共通の祖先からの変更を比較します。別々のデータセットへの変更は自動で統合します。両方で同じデータセットを変更した場合、結果が同じなら統合し、異なる場合は競合として停止します。統合した掲載情報からハッシュを再計算します。

ブランチ保護とレビューは運営者が管理します。FDL に承認機能はありません。

## fdl push

`fdl push [REMOTE]`

現在のブランチの履歴を非公開の[リポジトリ](/ja/spec/storage)に送ります。リモートの同名ブランチを更新できるのは fast-forward の場合だけです。未コミットの変更とローカルのタグは送りません。CSV や SQL は別途管理します。配信は別の操作です。

`REMOTE` はリポジトリのパスまたは URL です。初回の `push` または `pull` に成功すると、既定の保存先が未設定の場合に限りその値を記録します。保存先が未設定で引数もない場合や、履歴が分岐している場合は停止します。

## fdl pull

`fdl pull [REMOTE]`

同名のリモートブランチから現在のブランチを fast-forward します。未保存の変更や履歴の分岐がある場合は停止します。インストール済みの依存先には [fdl update](#fdl-update) を使います。

`fdl pull [REMOTE] --branch NAME`

別の端末で提案をレビューする場合に使います。手元に同名ブランチを作成するか、既存のブランチを fast-forward して切り替えます。他のブランチは変わりません。

## データセット名とパスの区別

`install`、`clone`、`update --from` で[レジストリの識別子](/ja/spec/registry)を指定するときは `handle/dataset` または `handle/dataset@version` を使います。`publish` の公開先は `handle/dataset` で指定し、公開するバージョンは `--tag` で選びます。

ローカルの相対パスは `./` または `../` で始めます。絶対パスも使えます。同名のディレクトリがあっても `example/coffee_shop` はレジストリの公開先、`./example/coffee_shop` はローカルの配布先です。

## fdl publish

データセットのプロジェクトで実行します。タグで選んだコミットからリリースを配布します。再ビルドや開発履歴の送信は行いません。

`--repository` を使う場合は `--tag` が必須です。それ以外では、現在のコミットにタグが一つだけある場合に限り省略できます。

### レジストリに公開する

`fdl publish HANDLE/NAME [--tag VERSION] [--registry URL]`

既定の公開先は [queria.io](/ja/integrations/queria) です。[公開先を変更](/ja/reference/configuration)することもできます。`HANDLE` の公開権限が必要です。`NAME` はデータセット名と一致させます。

サービスはリリースを検証し、掲載情報と固定したリリースへの参照をレジストリにコミットします。既存のバージョンは上書きできません。同じ内容で再試行できます。

- 直接公開できる場合、検証時から `main` の先頭が変わっていないことを条件に更新します。
- レビューが必要な場合、非公開の提案ブランチに保存し、`pending` とコミット ID を返します。`main` に取り込まれて配信されるまで[カタログ](/ja/guides/registry)には載りません。

### 手元のレジストリに追加する

`fdl publish HANDLE/NAME --tag VERSION --repository DIR`

`DIR` はレジストリの作業コピーです。現在のブランチに掲載情報と固定したリリースへの参照を自動でコミットします。リモートへの送信や配信は行いません。`--registry` とは併用できません。

### ストレージに直接配布する

`fdl publish PREFIX [--tag VERSION] [--no-latest]`

[配布先](/ja/guides/share)の `PREFIX` にはデータセット名まで含めます。レジストリのカタログには載りません。

`PREFIX/versions/VERSION/datapackage.json` にバージョンを記録し、最後に `PREFIX/latest` を更新します。過去のバージョンを追加するときは `--no-latest` で更新を省きます。内容の異なる既存のリリースは上書きできません。アクセス権や登録情報は変更しません。

## fdl export --registry

`fdl export --registry --output DIR`

運営者または配信用 CI がレジストリの最新の `main` で実行します。レビューが必要な場合は、実行前に運営者側で承認を確認します。専用の空ディレクトリに公開対象のリリースと[一覧ファイル](/ja/reference/registry-api)を生成します。非公開の履歴や提案は出力しません。

配信は別途行います。追加・撤回・既定の変更時は、バージョン一覧からルートまでハッシュを更新します。[配信の切り替え](/ja/spec/registry)が完了するまで、準備中のファイルは公開しません。

## fdl clone

`fdl clone --repository REMOTE DIRECTORY`

新しいディレクトリにデータセットまたはレジストリのリポジトリを複製し、`main` に切り替えます。`REMOTE` を `push` と `pull` の既定の保存先にします。

`fdl clone DESCRIPTOR DIRECTORY [--registry URL]`

新しいディレクトリを作り、プロジェクトを初期化します。ディレクトリ名はデータセット名の規則に従います。既存のディレクトリは使えません。指定したリリースを元のデータセット名でインストールし、ロックファイルに記録します。公開者の開発プロジェクトは複製しません。リモートデータのオフライン利用は保証しません。

## fdl install

`fdl install DESCRIPTOR [--as ALIAS] [--registry URL]`

データを使うディレクトリで実行します。既存のファイルがあっても、`fdl init` は不要です。`datapackage.json` は作成しません。

`install`、`clone`、`update --from` の `DESCRIPTOR` には次のいずれかを指定します。

| 取得先 | 例 | 通常の `fdl update` |
| --- | --- | --- |
| レジストリの既定のバージョン | `example/coffee_shop` | 更新する |
| 指定したバージョン | `example/coffee_shop@1.0.0` | 固定 |
| HTTPS の目録 | `https://data.example.org/coffee_shop/1.0.0/datapackage.json` | 固定 |
| 手元の目録 | `../releases/coffee_shop/versions/1.0.0/datapackage.json` | 固定 |

レジストリではバージョン一覧からリリースを選び、登録済みのハッシュと目録を照合します。既定のバージョン（`fdl:default`）が一つに決まらない場合は `@VERSION` を指定してください。

SQL ではデータセット名か、`--as` で指定した別名を使います。別の依存先と名前が衝突すると、ロックを変更せずにエラーを返します。[同名のデータセットや異なるバージョンを併用する](/ja/guides/install#データセット名が重複したとき)には、未使用の別名を指定します。

依存関係を検証してから、バージョンと参照先を [datapackage.lock](/ja/spec/lock) に記録します。検証済みのローカルファイルはハッシュ単位で `.fdl/` に保持します。リモートのデータは読み取り時にも通信が必要な場合があります。

## fdl update

```text
fdl update
fdl update ALIAS
fdl update ALIAS --from DESCRIPTOR [--registry URL]
```

引数を省略すると、バージョンを指定せずにレジストリから取得した依存先をまとめて更新します。`ALIAS` を指定すると、その別名だけを更新します。どちらも取得元のレジストリで公開者が指定した既定のバージョンを使います。

`@VERSION`、HTTPS URL、ローカルパスで取得した依存先は固定されます。別名を指定しても固定中はスキップします。未登録の別名はエラーです。

固定した版を切り替えるには `--from` で取得先を指定します。`HANDLE/NAME@VERSION` なら指定した版に固定し、`HANDLE/NAME` ならその場で既定のバージョンに切り替え、以降は通常の更新対象に戻します。

```sh
fdl update coffee_shop --from example/coffee_shop@1.0.1
```

検証に失敗した場合は全件の変更を取り消します。[依存関係の更新例](/ja/guides/dependencies)も参照してください。

## 終了ステータス

成功時は 0、失敗時は 0 以外を返し、原因を標準エラーに出力します。設定不備、入力不足、未対応の機能、アクセス拒否、整合性エラー、配布先の競合を区別します。検索の失敗を 0 件として扱うことはありません。

## Rust コアと CLI

FDL のコアと公式の `fdl` コマンドは Rust で実装しています。CLI は引数の解釈、結果の表示、終了ステータスを担当します。コアはデータセット定義の検証、依存関係の解決、配布物の整合性確認を担当します。コアの処理は CLI を起動せずに呼び出せます。

他の言語から読み取るときは、[データセットの配布形式](/ja/spec/) と [ロックファイル](/ja/spec/lock) の仕様に従います。Python や JavaScript からファイルを直接読む場合も、例えば `geo.main.places` は、新しいリリースが公開された後も CLI と同じ固定済みのリリースを参照します。
