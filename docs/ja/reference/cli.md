---
title: コマンド一覧
---

`fdl init` は親ディレクトリで実行します。他のコマンドは [datapackage.json](/ja/reference/project) があるディレクトリで実行し、相対パスはそこを起点に指定します。

## fdl init

`fdl init NAME`

`NAME/datapackage.json` を作り、バージョンを `1.0.0` にします。`NAME` がすでに存在すると失敗します。既存のプロジェクトを残すには別の名前を指定します。

初期状態の `"resources": []` は作業中の空のプロジェクトを表します。依存先のインストールと検索はすぐにできます。[Data Package](/ja/spec/) をビルドするにはリソースを 1 件以上追加します。

## fdl add

`fdl add PATH --table SCHEMA.TABLE [--type COLUMN=TYPE]...`

`datapackage.json` の `resources` に CSV を追加します。型を指定する列ごとに `--type` を繰り返します。指定した型と他の列の推論結果を `schema.fields` に記録します。表名が重複すると失敗します。入力を変更するには既存の設定を編集します。

## fdl build

入力と固定した依存関係を検査します。すべての表を一時領域で生成し、検証してから `dist/` を置き換えます。失敗時には前回の結果が残ります。再ビルドには記録済みの型を使います。

## fdl sql

`fdl sql QUERY`

最後に成功したビルドとインストール済みのパッケージに対し、読み取り専用のクエリを一つ実行します。手元の表は `schema.table`、依存先は `alias.schema.table` で参照します。引用符は名前の要素ごとに付けます。依存先だけを読む場合はビルド不要です。未定義の名前や曖昧な名前はエラーになります。

## fdl preview

ループバックアドレスの URL を表示し、停止するまで `fdl sql` と同じ表を読み取り専用で提供します。同じマシンからアクセスできます。

## fdl push

`fdl push PREFIX`

検証済みの成果物を `PREFIX/VERSION/` に転送します。配布先にはパッケージ名のディレクトリまで含めます。内容が同じなら再試行できます。内容が異なる場合は新しいバージョンが必要です。権限やレジストリの登録は変わりません。[配布手順](/ja/guides/share) を参照してください。

## fdl install

`fdl install DESCRIPTOR --as ALIAS`

ローカルの目録または HTTPS URL に未使用の SQL 名を付けます。依存関係を検証し、ローカルのファイルは検証後にハッシュ単位で `.fdl/` に保持します。選択結果を [datapackage.lock](/ja/spec/lock) に記録します。

## fdl update

`fdl update ALIAS --from DESCRIPTOR`

指定した依存先を明示的に変更します。未登録の名前を指定すると失敗します。他の直接依存のバージョンは維持します。[依存関係の管理](/ja/guides/dependencies) を参照してください。

## 終了ステータス

成功時は 0、失敗時は 0 以外を返し、原因を標準エラーに出力します。設定不備、入力不足、未対応の機能、アクセス拒否、整合性エラー、配布先の競合を区別します。検索の失敗を 0 件として扱うことはありません。
