# FDL CLI 0.51 の設計

[English](overview.md) · [設計判断の記録](decisions.ja.md)

> [パッケージの再設計](package-core.ja.md)で、決定72の目標と現行実装の差を確認できます。

FDL CLI 0.51 は、データセットを静的ファイルの置き場所から配布するための CLI です。配布物は HTTP の GET と Range だけで読め、標準の Apache Iceberg の読み手で SQL を実行できます。このページは、[設計判断の記録](decisions.ja.md)で決まった項目だけをまとめています。括弧内の番号は決定の番号です。

データセットの初版は既定で 1.0.0、`publish --minor` で 0.1.0 です。0 系では破壊的変更もマイナー更新になり、`publish --major` で 1.0.0 に移ります（#81）。

CLI は 0.51.0 の公開から1か月間、公開 API に破壊的変更がなければ 1.0.0 に上げます。破壊的変更を公開した場合は、その公開日から改めて1か月を数えます（#76）。

## 目的と目標

1. データセットを Apache Iceberg の表として配り、Iceberg を読める多くのツールから読めるようにする
2. 表には Iceberg v3 を採用し、説明には用途が合う Data Package の項目を利用する（決定72）
3. FDL をシンプルに保つ。データを作る処理、ブランチと merge、通知を持たない
4. npm のようなパッケージのライフサイクルにする。commit・push・publish、semver の番号、使う側が固定・互換の範囲・最新から選べること。使う側は、使っているバージョンをロックファイルに残せる
5. 静的ファイルを置ける場所ならどこからでも、誰でも配れるようにする。最初の利用者は Queria のデータセット
6. 読み手はコミットを固定した静的 Iceberg REST カタログの URL があれば、Data Package の目録を取得せずに表を読める（決定69、71）

## 採用する標準とツール

| 採用するもの | 使い道 |
| --- | --- |
| Apache Iceberg v3（Puffin の削除ベクトルを含む） | 読み手が SQL を実行する表 |
| Data Package の項目 | FDL のコミット目録の説明（決定72） |
| Data Package の Data Catalog（`profile: data-package-catalog`） | バージョン一覧とレジストリの一覧 |
| Parquet | データファイル |
| Semantic Versioning | バージョンの番号と範囲の指定 |
| SHA-256（`sha256:` を前に付ける） | ファイルと目録の `hash` |
| UUIDv7 | commit ID |
| HTTP の GET、Range、ETag | 置き場所からの読み取りと更新の検出 |
| Python 3.11 以降、DuckDB 2.x | 実装（決定77） |
| DuckDB と Icebird | 検証に使う読み手 |

採らないもの: DCAT 3 と CKAN との互換、ResourceSync、配布形式としての DuckLake（入力と、次のビルドのための写しに使う。決定18、57）、サーバーで動かす Iceberg REST Catalog（応答を静的なファイルとして置く）。

## 全体の流れ

![ソースとデータから commit を作り、置き場所に push し、publish でバージョン一覧に載せる。レジストリはバージョン一覧を読む](lifecycle.png)

1. 作業表の正本は DuckLake です。CSV、JSON、Parquet は `fdl table add` で同じカタログに取り込みます。コミットごとに Iceberg を生成します（決定80）。大きなデータは置き場所に直接書いてかまいません（決定16）
2. `fdl commit` は説明と主キーを検査し、プロファイルを計算し、親を記録した目録と各表の Iceberg スナップショットを手元に保存します。未 push の2コミットを `fdl diff` で比較できます（決定73）。
3. `fdl push`: commit を置き場所に送り、その置き場所の URL で Iceberg のメタデータを生成します。push しただけの commit は ID でしか読めません（決定2、14）
4. `fdl publish <commit>`: push 済みの commit に semver の番号を付け、バージョン一覧に載せます。データは送り直しません（決定14、15）

公開前の確認は、push した commit を ID で読んで行います。承認の手続きは置き場所やレジストリの側の機能で、FDL は持ちません（決定18）。毎日の自動更新では、CI が commit・push・publish を続けて実行します。

## 履歴

履歴は、commit が親をたどる一本道です。古いバージョンを直すために、古い commit を親にした commit を作れます。名前付きのブランチ、merge、clone、pull は持ちません（決定13）。commit はその時点の全体を表すので、新しい commit を公開せずに、古い commit だけを公開できます。

commit は git と同じく、時刻・作者・メッセージを持ちます。ソースのリポジトリの HEAD も `fdl:gitHead` に残します（決定43）。

## ソース

データセット全体の説明はソースの datapackage.json に書きます（決定30）。表は `<表>.fdl.yml` か、同じキーを frontmatter に書き本文をガイドにした `<表>.fdl.md` で説明します。語彙は多言語のタイトルと説明、列の役割（`role`、決定68）、集計、ライセンス、出典、収録範囲を含みます。`fdl commit` はこれを読んで検査し、書いた列が実在するかも確かめます。`fdl check` は commit せずに同じことをします（決定29）。

公開先、外部 DuckLake、dbt の設定は CLI が作業場所ごとに `.fdl/config.json` に保存する。認証情報は環境変数から渡す。設定はパッケージやロックに含めない（決定82）。データセットの識別子は `id`、説明のない表の表示方針は作業環境ごとの設定とします（決定83）。全データセットの移行後に `fdl config migrate` を削除します（決定84）。

語彙パッケージの特定の版が必要なときは、ほかのデータと同じく `dependencies` に宣言して固定します。列に `rdfType` を書くだけなら依存宣言は不要です。 列の `rdfType` には、値が表す対象の [RDF クラスの絶対 URI](https://datapackage.org/standard/table-schema/#rdftype) を指定できます。FDL は URI の形式を確認し、そのまま目録に保存します。URI への通信は行いません。クラスが同じでもコードの形式や基準日が違うことがあります。結合にはキーと値の確認が必要です。

## commit の目録

CLI は `datapackage-<ID>.json` に FDL の `$schema` を持つ目録を出力します。

- 表ごとにリソースを 1 つ作ります。表を持たずに、依存先を固定して `resources` に宣言したファイルを名前付きで公開することもできます（決定87）。
- 表のパスとファイル一覧は手元でも配信先でも Iceberg で管理します（決定74）。
- 列 ID と親コミットは `fdl:` で始まる項目に記録します。
- 置き場所の URL を書かない。上流は `dependencies` に URL とともに記録する（決定60）

説明は目録に持ち、SQL からは `read_json` で読みます。表と列の説明は、Iceberg のメタデータの標準の欄にも書きます（決定51）。profile（列の統計とサンプル行）は表ごとの JSON に分け、resource の `fdl:profile` から参照します（決定44）。

DuckLake を入力に使う場合は、作成時に現在のファイル一覧をカタログから読みます。コミットの確定後は Iceberg のスナップショットから参照先を解決します。 Python から `fdl.build` で SQLite の作業用カタログを準備・確定できます（決定78）。

## 置き場所の配置

```text
datapackage.json                 バージョン一覧
datapackage-<ID>.json            commit の目録（どの置き場所でも同じバイト列）
commits/ID                       パッケージ ID の予約（決定89）
commits/<ID>.db                  DuckLake カタログの写し。次のビルドが使う（決定57）
releases/<バージョン>.json       公開ごとの記録。一覧を作り直すときに使う（決定62）
catalog/<ID>/…                   その置き場所の URL で書いた Iceberg メタデータ
rest/v1/…, rest/<ID>/v1/…       静的な Iceberg REST Catalog
tables/…                         commit 間で共有するデータファイルと削除ファイル
profiles/<ハッシュ>.json         commit 間で共有する表ごとの profile
assets/…                         名前付きファイル、文書、表の行が参照するファイル（決定59・64・87）
```

目録の中のパスはデータセットのルートからの相対パスです。push は、データファイル、`catalog/` と `rest/<ID>/`、`datapackage-<ID>.json` の順に書くので、途中で止まっても読める状態は壊れません（決定10、42）。最新用の入口 `rest/v1/config` は、`overrides.prefix` で最新の commit のカタログへクライアントを案内します（決定41、65）。DuckLake の削除ファイルは Puffin の削除ベクトルに変換し、元の Parquet は書き直しません（決定10）。

Iceberg v3 のメタデータは絶対 URL を持つので、`catalog/` は置き場所ごとに生成します。バージョン一覧の `fdl:catalog` に既定の場所を記録します。共有表の場所は固定 REST から取得します（決定90）。読み手は選んだバージョンの `fdl:commit` を使い、すべての表で同じ `rest/<ID>` に接続します（決定69、71）。

## バージョン

ルートの datapackage.json がバージョン一覧です。Data Package の Data Catalog 形式（`profile: data-package-catalog`）で、1つの resource が公開した1つのバージョンです（決定19）。

| 項目 | 内容 |
| --- | --- |
| `path` | commit の目録への相対パス |
| `fdl:catalog` | コミット専用の既定の場所。表の解決には REST を使う |
| `hash` | commit の目録のバイト列の SHA-256 |
| `fdl:version` | semver の番号。番号のほかに名前は付けない（決定61） |
| `fdl:published` | publish した時刻 |
| `created`・`fdl:author`・`fdl:message` | commit の目録から写した時刻・作者・メッセージ |
| `fdl:restored` | 内容を戻した元の commit（任意、決定52） |
| `fdl:withdrawn` | 公開してはいけないデータとして、ファイルを消したバージョンの印（任意） |
| `fdl:expired` | 古くなったデータを消した時刻（任意） |

番号は `fdl publish` が、前に公開したバージョンとの差から決めます（決定15、54）。

- major — 表や列の削除・改名、列の型変更、主キーの変更・削除、一意キーや外部キーの削除
- minor — 表・列・キーの追加、文書の追加・削除、上流の差し替え
- patch — 行の更新、タイトルや説明の編集、既存文書の修正、同じ上流の版の更新

作る人は、上げ幅を大きくすることだけができます。使う側は、固定（`@1.4.27`）、互換の範囲（`@^1`）、最新（`@latest`）から選びます。

## フェデレーション

依存関係は `fdl add`、`fdl remove`、`fdl list` で操作する。表と公開先の操作は `fdl table` と `fdl host` に分ける。依存の追加で版を省略した場合は、解決した版 V に対して ^V を宣言し、V をロックする。

既定は Queria です。--registry または FDL_REGISTRY を指定した場合は、その基点だけを使います。名前は指定した基点の下の `owner/dataset/` に解決します。既定の登録先は `owner/dataset@範囲`、他の登録先は URL と範囲を宣言します。ロック形式 2 は各入力の宣言、URL、データセット ID、版、コミット ID、目録ハッシュを固定します。複数のレジストリの依存を一緒に使えます。公開時の ping は行いません。詳しくは[依存関係の仕様](../docs/ja/spec/dependencies.md)を参照してください。

## コマンド

| コマンド | 役割 |
| --- | --- |
| `fdl init` | datapackage.json、README.md、.gitignore を作る |
| `fdl table add` | 単一のファイルを表として取り込む |
| `fdl check` | commit せずに説明を読んで検査する |
| `fdl lock` | ビルドの入力を固定する |
| `fdl lock --verify` | 既存のロックを変更せずに宣言と公開先を検証する（#88） |
| `fdl commit` | 内容を確定させ、commit の目録を書く |
| `fdl diff` | 2つの commit の差を表示する |
| `fdl log` | 公開したバージョンを並べる |
| `fdl mirror` | オフラインで Iceberg を読むために公開済みの版を 1 件保存する（#79） |
| `fdl url` | バージョンを読む場所、または DuckDB で読む SQL を表示する |
| `fdl push` | commit を置き場所に送る |
| `fdl publish` | push 済みの commit に番号を付けて公開する |
| `fdl restore` | 前のバージョンの内容で commit を作る。公開すると新しい番号になる |
| `fdl fetch` | 公開したバージョンの DuckLake カタログを取ってくる |
| `fdl repair` | 記録からバージョン一覧を作り直す |
| `fdl expire` | 古いバージョンのデータを消す |
| `fdl unlock` | S3 のロックを表示し、実行元の停止を確認してから解放する（決定75） |
| `fdl withdraw` | 公開してはいけないデータを含むバージョンのファイルを消す |

名前は仮のもので、使う側のコマンド（install、update など）を決めた後にまとめて確定します（決定11）。

## まだ決まっていないこと

[設計判断の記録の未決事項](decisions.ja.md#未決事項)にあります。
