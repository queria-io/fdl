---
title: パッケージの追加と更新
description: 公開データを名前や URL で追加し、チームで同じ版を使います。
---

公開済みのカレンダーを使って日数を数えます。[CLI を用意](/ja/introduction/quick-start)し、空のフォルダから始めてください。Git の `user.name` が未設定なら、環境変数 `FDL_AUTHOR_NAME` に作成者名を指定します。

```sh
fdl init --name report
fdl install queria/calendar@1.2.1
fdl list
echo 'SELECT count(*) AS n FROM calendar.calendar.day' | fdl sql -
```

日数を表す列 `n` に 26,663 が表示されます。`fdl install` は利用する版を記録し、SQL の実行時に必要なデータを取得します。手元の CSV から自分の表を作る場合は [`fdl add`](/ja/creating/import) を使います。

`calendar.calendar.day` の最初の `calendar` がこのプロジェクトでの呼び名です。残りの `calendar.day` は提供元が付けた表名です。[SQL で集計する](/ja/using/sql)方法もご覧ください。

## 名前、URL、バージョンを選ぶ

名前は `所有者/パッケージ名` と書きます。既定のレジストリは Queria です。別のレジストリを使うには `--registry` または `FDL_REGISTRY` を指定します。以下はそれぞれ別の指定例です。

```sh
fdl install queria/calendar
fdl install 'queria/calendar@^1' --name dates
fdl install demo/shop --registry https://data.example.org/packages/
fdl install https://data.example.org/packages/demo/shop/ --name shop --version '^1.0.0'
```

初めて版を省略して追加すると、有効な最新版を選び、その版から始まる `^` 範囲を宣言します。`^1` は `^1.0.0` の省略形で、2 系には上がりません。URL を直接指定するときは `--name` が必要です。パッケージ名で指定すると、通常は最後の部分が依存名になります。

宣言は `datapackage.json` に、解決した URL、データセット ID、版、コミット ID、目録の SHA-256 と元の宣言は `fdl-lock.json` に保存されます。両方を Git で管理してください。詳しくは[依存関係の仕様](/ja/spec/dependencies)を参照してください。

依存名は `[a-z_][a-z0-9_]*` に一致する必要があり、環境変数の衝突を防ぐため `_version`・`_manifest`・`_token` で終わる名前は使えません。

## ロック済みバージョンを更新・検証する

- `fdl list` は、宣言した依存関係ごとのバージョン範囲とロック済みバージョンを一覧にします
- `fdl install` は、未ロックまたは変更された宣言だけを解決します（既にロック済みのバージョンは勝手に上げません）
- `fdl install --frozen` — 検証には既存の `fdl-lock.json` が必要です。通信前にすべての依存宣言とロックを照合し、各公開先で固定した版と目録のハッシュを検証します。検証ではファイルを作成・更新しません。
- `fdl update`（または `fdl update calendar`）は、宣言した SemVer 範囲に一致する最新の公開バージョンへロックを更新します
- `fdl uninstall calendar` は、`datapackage.json` と `fdl-lock.json` の両方から依存関係を削除します

依存の固定版だけを更新した場合も、`fdl commit` で記録できます。

`fdl update` は固定した `1.2.1` を別の版に変更しません。範囲を変えるときは、たとえば `fdl install 'queria/calendar@^1'` で宣言を変更し、`fdl update calendar` で更新します。

`dataset ID changed` と表示されたら、公開者と新しい ID を確認してください。依存名 `calendar` の参照先を意図的に変更する場合は、`fdl uninstall calendar` を実行し、確認したパッケージと版を `fdl install` で指定します。`fdl remove` はローカルの表を削除するコマンドです。

## 認証が必要な依存先

非公開の上流公開先には、依存ごとの環境変数または `~/.config/fdl/credentials.toml` で認証情報を渡します（[プライベート公開と認証](/ja/publishing/authentication)・[認証情報の仕様](/ja/spec/credentials)）。

- CI やシェルでは `FDL_DEP_<NAME>_TOKEN`（例: `FDL_DEP_CALENDAR_TOKEN`）を設定します。`FDL_TOKEN` は `--from` や `fdl mirror` で指定した公開先だけに送られ、依存先には転送されません
- または `~/.config/fdl/credentials.toml`（パーミッション `0600`）に、データセットのルート URL に適用される `token`・カスタム `headers`・`credential_process` を設定します
- トークンや秘密情報は `datapackage.json` や `fdl-lock.json` に書かないでください
