---
title: コマンド
description: fdl CLI のすべてのコマンドと環境変数、およびそれぞれが読み書きするもの。
---

ソースの `datapackage.json` があるディレクトリで実行します。スクリプトなどで別の場所から実行するには、`git -C` と同じように、コマンドの前に `-C DIR` または `--dir DIR` を指定します。各コマンドに `-h` または `--help` を付けると使い方を表示します。`fdl -V` または `fdl --version` で CLI のバージョンを表示します。

表の取り込みは `fdl add --help`、依存関係の設定は `fdl install --help` で確認できます。

`--to HOST` で `.fdl/config.json` の公開先を選びます。省くと公開先が 1 つならそれを、複数なら `default` を使います。`fdl log`・`fdl url`・`fdl diff`・`fdl export` に `--from URL` を渡すと、手元にプロジェクトがなくても HTTP 経由で公開データセットを読めます。認証が必要な公開先は `FDL_TOKEN` または `~/.config/fdl/credentials.toml` で認証します（[認証情報の仕様](/ja/spec/credentials)）。

依存を追加するには `fdl install queria/calendar` を実行します。既定は Queria です。別の[静的レジストリ](/ja/spec/dependencies)を使う場合は `--registry` を指定します。ローカルの表は `fdl add` で取り込みます。

## スクリプトでの利用

長いオプションは省略せず指定します。`-C DIR` の場合、取り込むファイル、SQL ファイル、エクスポート先の相対パスは DIR が基準です。

終了コードは成功が 0、実行時のエラーが 1、引数の構文エラーが 2 です。`run` と `duckdb` は起動した子プロセスの終了コードを返します。機械処理には `fdl list --json`、`fdl url`、`fdl export` の JSON を使います。表示メッセージや SQL の表組みは変わることがあります。

DuckDB で参照する依存先の別名には `lake`、`memory`、`temp`、`system` を避けます。例えば `fdl install city/lake --name lakes` とします。

## データセットを作る

| コマンド | すること |
| --- | --- |
| `fdl init [--name NAME]` | 現在のフォルダに `datapackage.json`・`README.md`・`.gitignore` を作ります。データセット名を省くとフォルダ名を小文字にして使います |
| `fdl add FILE [--replace] [--name [SCHEMA.]TABLE] [--type COLUMN=TYPE]... [--encoding ENCODING]` | CSV・JSON・Parquet のファイルを修飾名 `<schema>.<table>` のテーブルとして取り込みます。入れ子の `STRUCT`/`LIST`/`MAP` や `JSON` 列にも対応し、列 ID と Parquet フッターの統計を記録します。UTF-8 でない文字のファイルは `--encoding shift_jis` のように指定します |
| `fdl remove TABLE` | テーブルを次のコミットから外します。公開済みのバージョンには残ります |
| `fdl check` | ファイル、説明、依存関係と固定版の整合性を手元で調べる |
| `fdl status [--to HOST]` | 最後のコミット、そのコミットが公開先にあるか、まだコミットしていない変更を表示します |
| `fdl export [--from URL \| --to HOST] [VERSION] [--meta-only] [-o FILE \| --out-dir DIR]` | 正規化した FDL 目録を標準出力または `-o FILE` に出力します。`--out-dir DIR` では公開先と同じ `datapackage.json` と `assets/<sha256>` の一式を書き出します。`--meta-only` を付けると、手元にデータファイルが無くても説明だけを出力できます |

## 公開する

| コマンド | すること |
| --- | --- |
| `fdl host` | 公開先の追加と一覧表示に使うコマンドをまとめています |
| `fdl host add [STORE] [--url URL] [--name NAME]` | データセットの公開先を追加します。`STORE` は FDL がファイルを書くフォルダか `s3://` のアドレスで、省くと `site` です。`URL` は読む人がファイルを取得する場所で、フォルダでは省くと `http://localhost:8000/` になります。`NAME` は公開先が複数あるときに `--to` で選ぶための名前です |
| `fdl host list` | 公開先の名前・URL・ストアを一覧にします |
| `fdl host remove NAME` | 手元の登録を解除します。公開したファイルは残ります |
| `fdl config show` | この作業環境の設定を JSON で表示します |
| `fdl config ducklake CATALOG [--path PREFIX]` | 外部の DuckLake カタログを指定します。公開先のデータのプレフィックスは既定で `tables/` です |
| `fdl config unset ducklake` | 指定した設定を解除します。入力ファイルは残ります |
| `fdl publish [--profile] [--to HOST] [-m MESSAGE \| --message MESSAGE]... [--minor \| --major] [COMMIT]` | 必要に応じて変更をコミットし、公開先へ push して SemVer のバージョン番号を付け、最新のバージョンにします。変更が無ければ `nothing to publish` と表示します |
| `fdl commit [--profile] [--data-only \| --meta-only] [--to HOST] [-m MESSAGE \| --message MESSAGE]...` | データセットの全体か一部を、変更できないコミットとして固定し、その ID を出力します（公開前に `fdl diff` で確認する場合や、データとメタデータを分けて公開する場合に使います）。前のコミットから変わったところは標準エラーに出します |
| `fdl push [--to HOST] [COMMIT]` | コミットを公開先にコピーし、Iceberg v3 メタデータと静的な REST エンドポイントを書きます |
| `fdl ducklake` | DuckLake カタログを扱うコマンドをまとめています |
| `fdl ducklake fetch [--to HOST] [--pushed \| VERSION]` | 公開済みのバージョンか、最新のバージョンを基に最後に push したコミットの DuckLake カタログを取得し、その続きをビルドできるようにします |

`--profile` は新しいコミットに列統計とサンプル行を含めるときに指定します。固定済みのコミットの公開時に指定するとエラーになります。

未公開のコミットがある場合、`fdl publish` は作業内容がそのコミットと一致するときだけ再試行します。差分がある場合や検査に失敗した場合は停止します。固定した内容を公開するには `fdl publish COMMIT`、変更を含めるには先に `fdl commit` を実行してください。`-m` は新しく作るコミットの説明だけに使います。 未公開コミットがあるときに一部だけを公開する場合は `fdl commit --data-only` または `fdl commit --meta-only` の後に ID を指定してください。 `COMMIT` と `-m`・`--data-only`・`--meta-only` は同時に指定できません。`--data-only` は最新のバージョンの説明を引き継ぎ、`--meta-only` はデータを引き継ぎます。`publish --minor` は少なくともマイナーバージョンを、`--major` はメジャーバージョンを上げます。初回の `publish --minor` で `0.1.0` から始めると、破壊的変更もマイナー更新にとどめます。新しいコミットを `--major` で公開すると `1.0.0` に上がります。

作業中の目録を出力する場合は `fdl export` を使います。版を指定する場合は `fdl export --to HOST VERSION` または `fdl export --from URL VERSION` を使います。取得できない版を作業中の内容で置き換えることはありません。

### 同じ URL に新形式を追加する

`fdl host migrate [--to HOST] --id UUID --index-sha256 HEX [--yes]` は旧形式だけの公開先に、ローカルの HEAD を新しいメジャー版として追加します。通常の `publish` では移行しません。

1. 新旧の一覧行を読める CLI と SDK を先に配布します。0.55.0 の CLI は移行後の一覧を読めず、既存ロックの検証も新規の依存追加もできません。新 CLI で [旧ロックを検証](/ja/spec/dependencies)してください。
2. 旧版のビルドを停止し、旧版の書き手から書き込み権限を外します。移行には `releases/` の一覧取得権限も必要です。
3. 空の作業先で、登録済みの名前と UUID をソースの `name` と `id` に設定します。従来の保存先と配信 URL を設定し、すべての表と添付を用意します。旧版の目録を親に使いません。
4. 登録情報で確認した UUID を `ID` に、承認対象となる公開中の `datapackage.json` の元のバイト列の SHA-256 を `SHA` に設定します。ハッシュは接頭辞なしの小文字 64 桁です。以下の `site` はホスト名の例です。公開先が 1 つなら `--to site` を省略できます。

```sh
fdl commit -m "Rebuild snapshot"
fdl host migrate --to site --id "$ID" --index-sha256 "$SHA"
```

検査だけでは公開先に書き込みません。表示された版番号、コミット ID と公開 URL を確認し、公開するときだけ次を実行します。

```sh
fdl host migrate --to site --id "$ID" --index-sha256 "$SHA" --yes
```

中断した場合は、同じ HEAD、登録 ID と元のハッシュで再実行します。新しい版番号を予約済みなら `fdl host repair` でも一覧を復旧できます。旧公開記録が欠けている場合は、信頼できるバックアップから元の記録を復元してください。移行後の更新には通常の `fdl publish` を使います。[公開履歴の仕様](/ja/spec/layout)も参照してください。

## 依存関係

詳しくは[依存関係](/ja/guides/upstreams)と[依存関係の仕様](/ja/spec/dependencies)を見てください。

| コマンド | すること |
| --- | --- |
| `fdl install OWNER/DATASET[@REQ] [--name NAME] [--registry BASE]` | 名前から URL を解決して依存関係を固定します |
| `fdl install URL --name NAME [--version RANGE]` | `datapackage.json` に依存関係を宣言し、`fdl-lock.json` に解決結果を書き込みます |
| `fdl uninstall NAME` | `datapackage.json` と `fdl-lock.json` から依存関係を削除します |
| `fdl list` | 宣言した依存関係について、バージョン範囲とロック済みバージョンを一覧にします |
| `fdl install` | 未固定または宣言が変わった依存先だけを解決し、残りの固定版を維持します。 |
| `fdl install --frozen` | 既存のロックと全宣言を照合した後、配信先で固定版と目録ハッシュを検証します。ファイルは変更しません。 |
| `fdl update [NAME...]` | すべて、または指定した依存関係を、宣言した SemVer 範囲に一致する最新の公開バージョンへ更新します |
| `fdl sql FILE` | 固定した入力と作業先に接続して SQL を実行します。`-` で標準入力を読みます |
| `fdl duckdb [-- ARGS...]` | 同じ入力と作業先に接続した DuckDB CLI を開きます |
| `fdl run -- COMMAND [ARGS...]` | DuckLake の作業先と固定した依存先を環境変数で渡し、コマンドを実行します |
| `fdl list --json` | 依存宣言とロックを手元で照合し、固定内容をJSONで出力します。 |

## SQL と対話シェル

`fdl sql build.sql` と `fdl sql -` は、それぞれファイルと標準入力の全体を1つのトランザクションで実行します。途中で文が失敗すると、DuckDB は作業用 DuckLake の表定義と行の変更を取り消します。`COPY` で書き出したファイルは残ることがあります。

入力に `BEGIN`、`COMMIT`、`ROLLBACK` などのトランザクション制御文があると、FDL はどの文も実行せずに終了します。自分でトランザクションを管理するには `fdl duckdb` または `fdl.connect()` を使ってください。

`fdl duckdb` は PATH 上の `duckdb` を使います。FDL の Python 環境と同じバージョンを用意してください。接続後に初期コマンドを実行する例です。

```sh
fdl duckdb -- -cmd "SHOW DATABASES"
```

各コマンドは固定した依存先を公開先と照合します。表を持つ依存先は認証不要の HTTP(S) で配信してください。既定の書き込み先は作業用 DuckLake の `lake` です。信頼できる SQL と起動引数だけを使ってください。[SQL・Python・dbt の例](/ja/guides/upstreams)

## ビルドに渡す環境変数

`fdl -C DIR run -- COMMAND [ARGS...]` は DIR 直下でシェルを介さずに実行し、終了コードを引き継ぎます。依存宣言があれば起動前にロックと手元で照合します。依存がなければロックは不要です。

| 変数 | 子プロセスに渡す値 |
| --- | --- |
| `FDL_WORKING` | DuckLake カタログの絶対パス（既定は `.fdl/metadata.db`） |
| `FDL_DATA_PATH` | 末尾に `/` が付いたデータディレクトリの絶対パス（既定は `tables/`） |
| `FDL_DEP_<NAME>` | `<url>rest/<commit>`。表のないパッケージにはカタログが存在しない場合があります |
| `FDL_DEP_<NAME>_MANIFEST` | `<url>datapackage-<commit>.json` |
| `FDL_DEP_<NAME>_VERSION` | 固定したバージョン |

`fdl config ducklake` の指定を優先します。FDL が必要なディレクトリを作成し、子プロセスがカタログを作成します。`<NAME>` は依存名の大文字表記です。親の `FDL_DEP_*` は明示済みの `FDL_DEP_<NAME>_TOKEN` を除いて引き継ぎません。通常の親環境は継承するので、信頼できるコマンドを指定してください。認証ストアは読みません。[ビルド例](/ja/guides/upstreams)

## バージョンを扱う

| コマンド | すること |
| --- | --- |
| `fdl log [--to HOST \| --from URL]` | 公開済みのバージョンを新しい順に一覧にします |
| `fdl mirror URL DIRECTORY [--version VERSION] [--interval-ms MS]` | [選択した版を手元に保存](/ja/guides/reading#オフラインで読む)します。コミット ID とデータ・削除元・添付資料・プロファイルの重複を除いたファイル数を JSON で表示します |
| `fdl url [VERSION] [--from SOURCE \| --to HOST]` | 版、コミット、固定目録URLをJSONで出力。表があれば固定カタログURLも含みます。 |
| `fdl diff [--to HOST \| --from URL] OLD NEW` | 2 つのバージョンまたはコミットの間の変更を表示します |
| `fdl restore [--to HOST] [--data-only] VERSION (-m REASON \| --message REASON)...` | 以前のバージョンの内容をもう一度コミットします。`--data-only` で最新の説明を引き継ぎます |
| `fdl host expire [--to HOST] VERSION... [--yes] [--resume]` | 期限切れにするバージョンのデータ、Iceberg メタデータ、プロファイル、参照されなくなったアセット、コミット目録を削除します |
| `fdl host repair [--to HOST]` | 失われたか壊れたバージョンの一覧（`datapackage.json`）を `releases/` の記録から作り直します。有効な版の目録、Iceberg、REST 応答と参照ファイルの存在・サイズを確認してから一覧を更新します。データ全体のハッシュは再計算しません。 |
| `fdl host unlock [--to HOST] [--stopped-owner UUID]` | S3 の書き込みロックを表示します。停止を確認した実行の UUID を指定すると、ロックの更新がないことを確認して解放します |

`ducklake fetch`・`url`・`export`・`restore` にはバージョン番号かコミット ID を指定します。最初の 3 つでは省くと `latest` になります。`diff` の比較元と比較先にも `latest` を指定できます。`commit`・`publish`・`restore` では `-m` を繰り返すと段落を分けられます。

`expire` にはバージョン番号を指定します。`--yes` を付けるまでは削除対象を表示するだけです。中断した削除を完了するには `--resume` を付けます。削除は元に戻せません。

移行済みの公開先では旧版を失効させられません。新形式の版を失効させると、その版の個別目録と専用の Iceberg カタログ・REST 応答を削除し、共有されうるデータ、削除ファイル、添付、プロファイルはすべて残します。

## 環境変数

| 変数 | 用途 |
| --- | --- |
| `AWS_ACCESS_KEY_ID`・`AWS_SECRET_ACCESS_KEY`・`AWS_SESSION_TOKEN` | `s3://` のストアの認証情報 |
| `AWS_PROFILE`・`AWS_CONFIG_FILE`・`AWS_SHARED_CREDENTIALS_FILE` | `AWS_ACCESS_KEY_ID` を設定しないときに認証情報を読む AWS の設定 |
| `AWS_REGION` | ストアのリージョン。Cloudflare R2 では `auto` |
| `AWS_ENDPOINT_URL` | Amazon S3 以外のプロバイダーの S3 API のエンドポイント。バケットとプレフィックスは含めません |
| `FDL_AUTHOR_NAME`・`FDL_AUTHOR_EMAIL` | コミットに記録する作者。名前は指定が無ければ Git の `user.name` を使います。アドレスは指定したときだけ記録します |
| `FDL_REGISTRY` | `OWNER/DATASET` を解決する基点の URL です。既定は Queria です。`--registry` を優先します。URL 直指定と既存の依存には影響しません |
| `FDL_TOKEN` | `--from` または `fdl mirror` で指定した公開先だけに送る Bearer トークン（依存先には送りません） |
| `FDL_DEP_<NAME>_TOKEN` | 特定の依存関係 `<name>` に送る Bearer トークン（大文字） |
| `FDL_CREDENTIALS_FILE` | HTTP 認証情報ファイルのパス（既定は `~/.config/fdl/credentials.toml`、Unix ではパーミッション `0600`） |
