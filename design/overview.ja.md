# FDL CLI 0.51 の設計

`fdl add --files` で収録したファイルは Iceberg の `fdl.resources` に並ぶ（#103）。行からは `name` に外部キーを張る。各版は有効な行と明示したファイルの両方から参照する実体を保持する。

[English](overview.md) · [設計判断の記録](decisions.ja.md)

> [パッケージの再設計](package-core.ja.md)で、決定72の目標と現行実装の差を確認できます。

認証付きの依存先は Python 接続から DuckDB の Iceberg スキャナーと認証範囲を限定した HTTP Range 取得で読む（決定101）。dbt は同じ接続を使い、外部 CLI はローカル通信で同じ範囲を読む（決定102）。

FDL CLI 0.51 は、データセットを静的ファイルの置き場所から配布するための CLI です。配布物は HTTP の GET と Range だけで読め、標準の Apache Iceberg の読み手で SQL を実行できます。このページは、[設計判断の記録](decisions.ja.md)で決まった項目だけをまとめています。括弧内の番号は決定の番号です。

データセットの初版は既定で 1.0.0、`publish --minor` で 0.1.0 です。0 系では破壊的変更もマイナー更新になり、`publish --major` で 1.0.0 に移ります（#81）。

CLI は 0.51.0 の公開から1か月間、公開 API に破壊的変更がなければ 1.0.0 に上げます。破壊的変更を公開した場合は、その公開日から改めて1か月を数えます（#76）。

保存する依存宣言は常に URL と版の組とする。固定版の内容は変更できない。表の置換には `--replace` が必要（決定97）。

CLI の終了コード、型推論、公開 URL と認証の範囲は決定99に従います。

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

1. 作業表の正本は DuckLake です。CSV、JSON、Parquet は `fdl add` で同じカタログに取り込みます。コミットごとに Iceberg を生成します（決定80）。大きなデータは置き場所に直接書いてかまいません（決定16）
2. `fdl commit` は説明とキーを検証し、目録、Iceberg スナップショット、復旧記録を固定します。
3. `fdl push`: commit を置き場所に送り、その置き場所の URL で Iceberg のメタデータを生成します。push しただけの commit は ID でしか読めません（決定2、14）
4. `fdl publish <commit>`: push 済みの commit に semver の番号を付け、バージョン一覧に載せます。データは送り直しません（決定14、15）

公開前の確認は、push した commit を ID で読んで行います。承認の手続きは置き場所やレジストリの側の機能で、FDL は持ちません（決定18）。毎日の自動更新では、CI が commit・push・publish を続けて実行します。

## 履歴

履歴は、commit が親をたどる一本道です。古いバージョンを直すために、古い commit を親にした commit を作れます。名前付きのブランチ、merge、clone、pull は持ちません（決定13）。commit はその時点の全体を表すので、新しい commit を公開せずに、古い commit だけを公開できます。

commit は git と同じく、時刻・作者・メッセージを持ちます。ソースのリポジトリの HEAD も `fdl:gitHead` に残します（決定43）。

## ソース

データセット全体の説明はソースの datapackage.json に書きます（決定30）。表は `<表>.fdl.yml` か、同じキーを frontmatter に書き本文をガイドにした `<表>.fdl.md` で説明します。語彙は多言語のタイトルと説明、列の役割（`role`、決定68）、集計、ライセンス、出典、収録範囲を含みます。`fdl commit` はこれを読んで検査し、書いた列が実在するかも確かめます。`fdl check` は commit せずに同じことをします（決定29）。

トークン認証付き S3 ゲートウェイでは読み書きに同じデータセット URL を使える（決定104）。

公開先と外部 DuckLake の設定だけを `.fdl/config.json` に保存する。認証情報は別に管理する。パッケージ識別子には `id` を使う。カタログの掲載条件やビルドツールの設定は各ツールが管理する（決定90）。

語彙パッケージの特定の版が必要なときは、ほかのデータと同じく `dependencies` に宣言して固定します。列に `rdfType` を書くだけなら依存宣言は不要です。 列の `rdfType` には、値が表す対象の [RDF クラスの絶対 URI](https://datapackage.org/standard/table-schema/#rdftype) を指定できます。FDL は URI の形式を確認し、そのまま目録に保存します。URI への通信は行いません。クラスが同じでもコードの形式や基準日が違うことがあります。結合にはキーと値の確認が必要です。

## commit の目録

CLI は `datapackage-<ID>.json` に FDL の `$schema` を持つ目録を出力します。

- 表ごとにリソースを 1 つ作ります。表を持たずに、依存先を固定して `resources` に宣言したファイルを名前付きで公開することもできます（決定87）。
- 表のパスとファイル一覧は手元でも配信先でも Iceberg で管理します（決定74）。
- 列 ID、採番済みの最大 ID、精密な型、入れ子の構造は Iceberg に記録します。固定版の REST カタログから物理スキーマを取得します。目録には列名、一般的な型、説明、キーを残します。表のないパッケージでは Iceberg を参照する必要はありません。
- 置き場所の URL を書かない。上流は `dependencies` に URL とともに記録する（決定60）

プロファイルの生成は任意です。列統計とサンプル行を含める場合は、新しいコミットを作るときに `fdl commit --profile` または `fdl publish --profile -m "Update"` を使います。公開前にサンプルの内容を確認してください。固定済みのコミットに後から追加することはできません。

DuckLake を入力に使う場合は、作成時に現在のファイル一覧をカタログから読みます。コミットの確定後は Iceberg のスナップショットから参照先を解決します。 Python から `fdl.build` で SQLite の作業用カタログを準備・確定できます（決定78）。

## 置き場所の配置

```text
datapackage.json                 バージョン一覧
datapackage-<ID>.json            commit の目録（どの置き場所でも同じバイト列）
commits/ID                       名前と ID の予約（決定91）
commits/<ID>/recovery.json       作成者向けの復旧情報
commits/<ID>.db                  DuckLake カタログの写し。次のビルドが使う（決定57）
releases/<バージョン>.json       公開ごとの記録。一覧を作り直すときに使う（決定62）
catalog/<ID>/…                   その置き場所の URL で書いた Iceberg メタデータ
rest/<ID>/v1/…                  静的な Iceberg REST Catalog
tables/…                         commit 間で共有するデータファイルと削除ファイル
profiles/<ハッシュ>.json         commit 間で共有する表ごとの profile
assets/…                         名前付きファイル、文書、表の行が参照するファイル（決定59・64・87）
```

`latest` は `fdl url` またはバージョン一覧で一度だけ解決し、同じ版の全テーブルを `<url>/rest/<commit>` から読みます。表がある場合に限り、コミットごとに固定版の Iceberg REST カタログを 1 つ作成します。

表は `rest/<commit>` から読みます。Iceberg メタデータには公開先の絶対 URL が含まれます。

## バージョン

SemVer は `name` だけに記録します。`fdl log` は版番号、コミット ID、公開日時を表示します。失効は `fdl:expired` で示し、失効した版の目録が残っていれば書き手が削除途中と判断します。この決定は旧レイアウト、公開順序、互換性に関する従来の決定に優先します。

新旧の一覧行に対応した読み手を先に配布します。既存の URL と ID を維持する場合は、旧版の書き込みを停止し、`fdl host migrate` で次のメジャー版を追加します（決定 100）。

新形式の公開時は `releases/<version>.json` を条件付きで作成してから一覧を更新します。版の情報に加え、2 回目から `previous` に直前の版番号を記録します。これにより通常の公開時はオブジェクト一覧を取得せずに途中の欠落を検出できます。失効時も `releases/<version>.expired.json` に UTC の失効日時を記録してから一覧を更新します。これらの記録は変更せずに保管します。`fdl host repair` は予約済みの識別情報と有効な版の目録を照合し、記録から一覧を作り直します。一覧から記録を補う処理はありません。

| 項目 | 内容 |
| --- | --- |
| `path` | commit の目録への相対パス |
| `hash` | commit の目録のバイト列の SHA-256 |
| `name` | SemVer |
| `fdl:published` | publish した時刻 |
| `fdl:commit` | UUIDv7 |
| `fdl:expired` | 古くなったデータを消した時刻（任意） |

番号は `fdl publish` が、前に公開したバージョンとの差から決めます（決定15、54）。

- major — 表や列の削除・改名、列の型変更、主キーの変更・削除、一意キーや外部キーの削除
- minor — 表・列・キーの追加、文書の追加・削除、上流の差し替え
- patch — 行の更新、タイトルや説明の編集、既存文書の修正、同じ上流の版の更新

作る人は、上げ幅を大きくすることだけができます。使う側は、固定（`@1.4.27`）、互換の範囲（`@^1`）、最新（`@latest`）から選びます。ゲートウェイが配信する URL では、バージョンをパスの段にします（`/@1.4.27/`、#91）。

## フェデレーション

依存関係は `fdl install`、`fdl uninstall`、`fdl list` で操作する。手元の表には `fdl add` と `fdl remove` を使う（決定98）。依存の追加で版を省略した場合は、解決した版 V に対して ^V を宣言し、V をロックする。

既定は Queria です。--registry または FDL_REGISTRY を指定した場合は、その基点だけを使います。名前は指定した基点の下の `owner/dataset/` に解決します。既定の登録先は `owner/dataset@範囲`、他の登録先は URL と範囲を宣言します。ロック形式 2 は各入力の宣言、URL、データセット ID、版、コミット ID、目録ハッシュを固定します。複数のレジストリの依存を一緒に使えます。公開時の ping は行いません。詳しくは[依存関係の仕様](../docs/ja/spec/dependencies.md)を参照してください。

## コマンド

| コマンド | 役割 |
| --- | --- |
| `fdl init` | datapackage.json、README.md、.gitignore を作る |
| `fdl add FILE` | 単一のファイルを表として取り込む |
| `fdl remove TABLE` | 作業中の表を削除する |
| `fdl install SOURCE [--name NAME]` | 依存を追加し、版を固定する。URL には名前が必要 |
| `fdl uninstall NAME` | 依存宣言と固定版を削除する |
| `fdl update [NAME...]` | 宣言範囲内で固定版を更新する |
| `fdl check` | ファイル、説明、依存関係と固定版の整合性を手元で調べる |
| `fdl install` | ビルドの入力を固定する |
| `fdl sql FILE` | 固定した入力と作業先に接続し、ファイルまたは標準入力（`-`）全体を1つのトランザクションで実行します（決定96） |
| `fdl duckdb [-- ARGS...]` | 同じ入力と作業先に接続した DuckDB CLI を開きます |
| `fdl run -- COMMAND [ARGS...]` | DuckLake の作業先と固定した依存先を環境変数で渡し、コマンドを実行します |
| `fdl install --frozen` | 既存のロックを変更せずに宣言と公開先を検証する（#88） |
| `fdl commit` | 内容を確定させ、commit の目録を書く |
| `fdl diff` | 2つの commit の差を表示する |
| `fdl log` | 公開したバージョンを並べる |
| `fdl mirror` | オフラインで Iceberg を読むために公開済みの版を 1 件保存する（#79） |
| `fdl url` | 版、コミット、固定目録URLをJSONで出力する。表があるときは固定カタログURLも含める |
| `fdl push` | commit を置き場所に送る |
| `fdl publish` | push 済みの commit に番号を付けて公開する |
| `fdl restore` | 前のバージョンの内容で commit を作る。公開すると新しい番号になる |
| `fdl ducklake fetch` | 公開したバージョンの DuckLake カタログを取ってくる |
| `fdl host migrate` | 旧履歴を検証し、`--yes` で新形式の最初のメジャー版を同じ URL に公開する |
| `fdl host repair` | 記録からバージョン一覧を作り直す |
| `fdl host expire` | 古いバージョンのデータを消す |
| `fdl host unlock` | S3 のロックを表示し、実行元の停止を確認してから解放する（決定75） |

## まだ決まっていないこと

[設計判断の記録の未決事項](decisions.ja.md#未決事項)にあります。

## 固定版の DuckLake を選択して公開する (#105)

最初の `push` または `publish` で `--ducklake` を指定すると、公開目録より先に `catalog/<commit>/metadata.db` を生成する。 公開用 DB は DuckDB v1.5.0 のストレージ形式と DuckLake 1.0 を使う。読み取りには既定の拡張機能を使う場合、DuckDB 1.5.2 以上が必要になる。
