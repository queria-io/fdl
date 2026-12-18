---
title: 設定
---

ビルドの内容は [datapackage.json](/ja/reference/project) に記述し、レジストリは CLI で設定します。ローカルパスや目録の URL を直接指定する場合、レジストリの設定は不要です。

[DuckDB 拡張](/ja/integrations/duckdb)は CLI の設定を読みません。既定の queria.io 以外を使う場合は、接続時に `REGISTRY` を指定します。

## 接続先の決まり方

データセットを名前で指定すると、CLI は次の順で接続先を選びます。URL には HTTPS のオリジンを指定し、認証情報、パス、クエリ、フラグメントは含めません。

1. コマンドの `--registry URL` オプション
2. `@example` など、公開者名に完全一致するユーザー設定
3. ユーザーが設定した既定のレジストリ
4. 公式 CLI の初期設定である [queria.io](/ja/integrations/queria)

[レジストリの初期化](/ja/reference/cli#fdl-init)では `--registry URL` で配信先を明示します。`--repository DIR` でリリースを追加するときは、作業コピーに保存した設定を使います。

```sh
fdl config set registry https://registry.example.org
fdl config set @team:registry https://internal.example.org
fdl config get @team:registry
fdl config unset @team:registry
fdl config unset registry
```

`set` はユーザー設定を保存し、`get` はそのキーに適用される接続先を表示します。`unset` は指定した設定だけを削除します。認証には各サービスの手順を使い、プロジェクトに認証情報を保存しません。

通信や解決に失敗しても別のレジストリに問い合わせません。設定を変更しても[ロックファイル](/ja/spec/lock)は変わりません。依存先を変更するには明示的に更新します。
