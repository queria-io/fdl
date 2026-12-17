---
title: 設定
---

[datapackage.json](/ja/reference/project) にはビルドする内容を記述します。レジストリの選択は CLI 側の設定です。ローカルパスや目録の URL を直接指定するときは不要です。

この設定は CLI に適用します。[DuckDB 拡張](/ja/integrations/duckdb)は CLI の設定を読み込みません。既定の Queria 以外を使う場合は、接続時に `REGISTRY` を指定します。

## 接続先の決まり方

名前でデータセットを指定した場合は、次の順に最初に該当する接続先を使います。URL は HTTPS のオリジンとし、認証情報、パス、クエリ、フラグメントは含めません。

1. コマンドの `--registry URL` オプション
2. `@example` など、公開者名に完全一致するユーザー設定
3. ユーザーが設定した既定のレジストリ
4. 公式 CLI の初期設定である [Queria](/ja/integrations/queria)

```sh
fdl config set registry https://registry.example.org
fdl config set @team:registry https://internal.example.org
fdl config get @team:registry
fdl config unset @team:registry
fdl config unset registry
```

`set` はユーザー設定を保存し、`get` はそのキーに適用される接続先を表示します。`unset` は指定した設定だけを削除します。認証には各サービスの手順を使い、プロジェクトに認証情報を保存しません。

通信や解決に失敗しても別のレジストリに問い合わせません。設定を変更しても[ロックファイル](/ja/spec/lock)は変わりません。依存先を変更するには明示的に更新します。
