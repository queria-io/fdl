---
title: 設定
---

`fdl config` で、データセットの取得や公開に使う[レジストリ](/ja/concepts/registries)をユーザーごとに設定します。初期設定は [queria.io](/ja/integrations/queria) です。ビルドの設定はプロジェクトの [datapackage.json](/ja/reference/project) に記述します。

## 接続先を確認する

1 行目は既定の接続先、2 行目は `finance/sales` など公開者名が `finance` のデータセットに適用される接続先を表示します。

```sh
fdl config get registry
fdl config get finance:registry
```

## 接続先の決まり方

`fdl publish HANDLE/NAME --tag VERSION --repository DIR` は手元のレジストリにだけコミットします。`--registry` は併用できません。

名前を指定してサービスに接続する場合（`fdl install`、`fdl clone`、`fdl update --from`、`fdl publish`）は、上から順に最初に該当する接続先を使います。

1. そのコマンドの `--registry URL`
2. 公開者名に完全一致する設定（例 `finance:registry`）
3. ユーザー設定の `registry`
4. `https://queria.io`

接続に失敗したり、データセットが見つからなかったりしても、別のレジストリには問い合わせません。配布用の `datapackage.json` を HTTPS URL やローカルパスで直接指定する場合、レジストリは使いません。

## 接続先を変更する

以下の URL は実際の接続先に置き換えてください。HTTPS のオリジンだけを指定し、認証情報、パス、クエリ、フラグメントは含めません。認証は各サービスの手順に従い、プロジェクトに認証情報を保存しないでください。

### 今回だけ指定する

```sh
fdl install finance/sales --registry https://internal.example.org
```

ユーザー設定は変わりません。

### 公開者ごとに設定する

経理部のデータだけを[社内レジストリ](/ja/use-cases/internal-catalog)から取得する例です。公開先も変わるので、`fdl publish` の前に `get` で確認します。

```sh
fdl config set finance:registry https://internal.example.org
fdl config get finance:registry
```

### 既定の接続先を変更する

```sh
fdl config set registry https://registry.example.org
```

`finance:registry` を設定していれば、`finance/sales` の接続先は引き続き `https://internal.example.org` です。

### 設定を削除する

`finance` だけを既定の接続先に戻します。

```sh
fdl config unset finance:registry
```

ユーザー設定の既定値を削除するには、次のコマンドを使います。ほかの公開者別の設定は残ります。

```sh
fdl config unset registry
```

## 取得済みのデータセットへの影響

設定を変えても [datapackage.lock](/ja/spec/lock) は変わりません。`fdl update` と `fdl update sales` は、更新対象のデータセットを取得元のレジストリで確認します。バージョンを指定して取得したものは更新しません。

取得済みの `sales` を別のレジストリの `1.0.1` に切り替えるには、[`--from` で取得先を指定](/ja/guides/dependencies)します。

```sh
fdl update sales --from finance/sales@1.0.1 --registry https://new.example.org
```

## CLI の接続先設定を使わない操作

- [レジストリの作成](/ja/reference/cli#fdl-init)では `fdl init NAME --registry URL` で配信先を指定します。
- `fdl publish` に `--repository DIR` を付けると、レジストリの作業コピーの設定を使います。`--registry` とは併用できません。
- [DuckDB 拡張](/ja/integrations/duckdb)から直接接続するときは、既定の queria.io 以外を使う場合に `REGISTRY` を指定します。`fdl duckdb` は手元のロックファイルを読みます。
